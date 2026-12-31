import json
import subprocess
import tempfile
import unittest
from functools import partial
from pathlib import Path

from claude_projects.history_index import DirectTranscripts
from claude_projects.session_namer import ConversationNamer, ask_claude, clean_suggestion, digest
from claude_projects.transcripts import Conversation
from tests.support import cli_user, write_transcript

SID = "38185197-ecb0-41dd-9ec7-1703134e950f"


class DigestTest(unittest.TestCase):
    def test_lists_every_prompt_when_they_fit(self):
        self.assertEqual(digest(["fix login", "add tests"]), "- fix login\n- add tests")

    def test_keeps_the_opening_and_the_latest_prompts_when_too_long(self):
        prompts = [f"p{index} " + "x" * 190 for index in range(100)]
        text = digest(prompts)
        self.assertLessEqual(len(text), 6000)
        self.assertTrue(text.startswith("- p0 "))
        self.assertIn("- p99 ", text)
        self.assertIn("- p4 ", text)
        self.assertNotIn("- p50 ", text)


class CleanSuggestionTest(unittest.TestCase):
    def test_strips_quotes_trailing_period_and_extra_lines(self):
        self.assertEqual(clean_suggestion('"Herdr-style iTerm panel."\nBecause...'), "Herdr-style iTerm panel")

    def test_rejects_empty_or_rambling_answers(self):
        for text in ("", "   ", "Here is a good name for this session that the user can recognise later on"):
            with self.subTest(text=text):
                self.assertIsNone(clean_suggestion(text))


class FakeRun:
    def __init__(self, stdout="Herdr-style iTerm panel\n", returncode=0, error=None):
        self.stdout, self.returncode, self.error, self.calls = stdout, returncode, error, []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(command, self.returncode, self.stdout, "")


class AskClaudeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        write_transcript(self.dir, SID, [cli_user("make iTerm look like Herdr"), cli_user("add a usage footer")])

    def tearDown(self):
        self.tmp.cleanup()

    def ask(self, run, session_id=SID):
        return ask_claude(Conversation(session_id, "/p", "t", "p", False, "Herdr look-alike"), projects=self.dir, run=run)

    def test_asks_a_small_model_without_tools_hooks_or_saved_session(self):
        run = FakeRun()
        self.assertEqual(self.ask(run), "Herdr-style iTerm panel")
        command, kwargs = run.calls[0]
        for flag in ("-p", "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, command)
        self.assertEqual(command[command.index("--model") + 1], "haiku")
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertTrue(json.loads(command[command.index("--settings") + 1])["disableAllHooks"])
        self.assertIn("<opening_topic>Herdr look-alike</opening_topic>", kwargs["input"])
        self.assertIn("- make iTerm look like Herdr\n- add a usage footer", kwargs["input"])

    def test_failures_give_no_name(self):
        for run in (FakeRun(returncode=1), FakeRun(error=subprocess.TimeoutExpired("claude", 90)),
                    FakeRun(error=FileNotFoundError("claude")), FakeRun(stdout="")):
            with self.subTest(run=run.__dict__):
                self.assertIsNone(self.ask(run))

    def test_no_transcript_or_no_prompts_never_calls_claude(self):
        write_transcript(self.dir, "00000000-0000-4000-8000-000000000000", [cli_user("<command-name>/clear</command-name>")])
        run = FakeRun()
        self.assertIsNone(self.ask(run, "11111111-1111-4111-8111-111111111111"))
        self.assertIsNone(self.ask(run, "00000000-0000-4000-8000-000000000000"))
        self.assertEqual(run.calls, [])

    def test_a_dangling_link_beside_the_transcript_is_passed_over(self):
        (self.dir / "moved").mkdir()
        (self.dir / "moved" / f"{SID}.jsonl").symlink_to(self.dir / "gone")
        self.assertEqual(self.ask(FakeRun()), "Herdr-style iTerm panel")


def namer_of(found, ask):
    """A namer whose lookup of SID gives `found`."""
    transcripts = {SID: (found, 0.0)} if found else {}
    return ConversationNamer(lambda **_: transcripts, ask=ask)


def conversation(named=False, ai_title="Tab title"):
    return Conversation(SID, "/p", "t", "p", named, ai_title)


class ConversationNamerTest(unittest.TestCase):
    def test_prefers_claudes_name_for_the_whole_conversation(self):
        namer = namer_of(conversation(), ask=lambda found: f"Whole {found.ai_title}")
        self.assertEqual(namer(SID), "Whole Tab title")

    def test_falls_back_to_the_tab_title(self):
        self.assertEqual(namer_of(conversation(), ask=lambda found: None)(SID), "Tab title")

    def test_leaves_alone_named_unknown_or_unnameable_conversations(self):
        never = lambda found: self.fail("asked Claude")  # noqa: E731
        self.assertIsNone(namer_of(conversation(named=True), ask=never)(SID))
        self.assertIsNone(namer_of(None, ask=never)(SID))
        self.assertIsNone(namer_of(conversation(ai_title=""), ask=lambda found: None)(SID))

    def test_leaves_alone_a_name_that_sits_only_in_the_middle_of_a_big_conversation(self):
        filler = {"type": "assistant", "text": "x" * (1 << 20)}  # one line as long as the tail the two-ends read takes
        named = {"type": "custom-title", "customTitle": "Mine", "sessionId": SID}
        with tempfile.TemporaryDirectory() as folder:
            write_transcript(folder, SID, [cli_user("p"), filler, named, filler])
            namer = ConversationNamer(partial(DirectTranscripts, folder), ask=lambda found: self.fail("asked Claude"))
            self.assertIsNone(namer(SID))


if __name__ == "__main__":
    unittest.main()
