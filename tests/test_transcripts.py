import tempfile
import unittest
from pathlib import Path

from claude_projects.transcripts import Conversation, ended_tasks, is_session_id, read_conversation, read_conversation_fast, user_prompts
from tests.support import SID, cli_user, end_notice, folder_name, write_transcript


class ReadConversationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def folder(self, relative):
        path = self.dir / "disk" / relative
        path.mkdir(parents=True)
        return path

    def read(self, records):
        return read_conversation(write_transcript(self.dir, SID, records))

    def test_reads_id_cwd_prompt_and_title(self):
        found = self.read([cli_user("fix the sleep log"), {"type": "ai-title", "aiTitle": "pawpy sleep fix"}])
        self.assertEqual(found, Conversation(SID, "/Users/me/p/pawpy", "pawpy sleep fix", "fix the sleep log", False, "pawpy sleep fix"))

    def test_custom_title_beats_ai_title_beats_prompt(self):
        ai = {"type": "ai-title", "aiTitle": "ai"}
        custom = {"type": "custom-title", "customTitle": "mine"}
        self.assertEqual(self.read([cli_user("p"), ai, custom]).title, "mine")
        self.assertEqual(self.read([cli_user("p"), custom, ai]).title, "mine")
        self.assertEqual(self.read([cli_user("p"), ai]).title, "ai")
        self.assertEqual(self.read([cli_user("p")]).title, "p")

    def test_named_only_when_the_user_or_rename_gave_it_a_title(self):
        self.assertTrue(self.read([cli_user("p"), {"type": "custom-title", "customTitle": "mine"}]).named)
        self.assertFalse(self.read([cli_user("p"), {"type": "ai-title", "aiTitle": "ai"}]).named)
        self.assertFalse(self.read([cli_user("p"), {"type": "custom-title", "customTitle": "  "}]).named)

    def test_keeps_the_tab_title_apart_from_the_title(self):
        records = [cli_user("p"), {"type": "ai-title", "aiTitle": "Tab title"}, {"type": "custom-title", "customTitle": "mine"}]
        self.assertEqual((self.read(records).title, self.read(records).ai_title), ("mine", "Tab title"))
        self.assertEqual(self.read([cli_user("p")]).ai_title, "")

    def test_a_conversation_moved_to_the_background_names_the_one_it_went_on_as(self):
        new = "5c1f0a6e-2b77-4a4b-9d3f-8e2c6b1a7f20"
        moved = {"type": "continued-in", "sessionId": SID, "continuedInSessionId": new}
        middle = [{"type": "assistant", "message": {"content": "x" * 200}}] * 200
        path = write_transcript(self.dir, SID, [cli_user("p")] + middle + [moved, {"type": "last-prompt"}])
        self.assertEqual(read_conversation(path).continued_in, new)
        self.assertEqual(read_conversation_fast(path, limit=4096, head=1024, tail=1024).continued_in, new)
        self.assertEqual(self.read([cli_user("p"), dict(moved, continuedInSessionId="../../x")]).continued_in, "")

    def test_a_link_the_conversation_was_used_after_does_not_count(self):
        # F-FBC-CR-002: one rule for both readers, also with the link at one end of a big file and the use at the other
        new, again = "5c1f0a6e-2b77-4a4b-9d3f-8e2c6b1a7f20", "9b0d2c51-5f4e-4f55-8a53-0c0e2a7f1d11"
        moved = {"type": "continued-in", "sessionId": SID, "continuedInSessionId": new}
        reply = {"type": "assistant", "message": {"content": "x" * 200}}
        cases = {"asked since": ([moved, cli_user("more")], ""), "answered since": ([reply] * 200 + [moved, reply], ""),
                 "used long after": ([moved] + [reply] * 200, ""),
                 "moved again": ([moved, cli_user("more"), dict(moved, continuedInSessionId=again)], again),
                 "odd records": ([moved, {"type": ["user"], "note": {"type": "user"}}], new)}
        for case, (records, expected) in cases.items():
            with self.subTest(case):
                path = write_transcript(self.dir, SID, [cli_user("p"), *records])
                fast = read_conversation_fast(path, limit=4096, head=1024, tail=1024)
                self.assertEqual((read_conversation(path).continued_in, fast.continued_in), (expected, expected))

    def test_user_prompts_lists_what_the_user_typed_in_order(self):
        tool_result = cli_user([{"type": "tool_result", "content": "ok"}])
        records = [cli_user("first ask"), tool_result, cli_user("<command-name>/clear</command-name>"),
                   cli_user("meta", isMeta=True), {"type": "assistant", "message": {"content": "reply"}}, cli_user("second ask")]
        self.assertEqual(user_prompts(write_transcript(self.dir, SID, records)), ["first ask", "second ask"])

    def test_fast_read_takes_the_first_prompt_and_the_latest_title_from_the_two_ends_of_a_big_file(self):
        middle = [{"type": "ai-title", "aiTitle": "old title"}] + [{"type": "assistant", "message": {"content": "x" * 200}}] * 200
        path = write_transcript(self.dir, SID, [cli_user("first ask")] + middle + [{"type": "ai-title", "aiTitle": "latest title"}])
        found = read_conversation_fast(path, limit=4096, head=1024, tail=1024)
        self.assertEqual((found.prompt, found.title), ("first ask", "latest title"))

    def test_the_folder_is_where_claude_was_started_though_the_shell_moved_below_it(self):
        home = self.folder("home")
        notes = str(home / ".claude" / "notes")
        records = [cli_user("p", cwd=str(home)), {"type": "assistant", "message": {"content": "x" * 4000}},
                   cli_user("q", cwd=notes), {"type": "attachment", "cwd": notes}]
        path = write_transcript(self.dir, SID, records, project=folder_name(home))
        self.assertEqual(read_conversation(path).cwd, str(home))
        self.assertEqual(read_conversation_fast(path, limit=1024, head=8, tail=1024).cwd, str(home))

    def test_a_conversation_moved_into_a_project_is_filed_under_that_project(self):
        home, app = self.folder("home"), self.folder("home/work/app")
        records = [cli_user("p", cwd=str(home)), cli_user("q", cwd=str(app)), {"type": "attachment", "cwd": str(app / "src")}]
        self.assertEqual(read_conversation(write_transcript(self.dir, SID, records, project=folder_name(app))).cwd, str(app))

    def test_a_start_folder_that_is_gone_gives_way_to_the_first_prompts(self):
        home = self.folder("home")
        records = [cli_user("p", cwd=str(home)), {"type": "attachment", "cwd": str(home / "worktree")}]
        self.assertEqual(read_conversation(write_transcript(self.dir, SID, records, project=folder_name(home / "worktree"))).cwd, str(home))

    def test_the_first_prompts_folder_when_no_folder_matches_the_transcripts(self):
        records = [cli_user("p", cwd="/Users/me/p/pawpy"), {"type": "attachment", "cwd": "/elsewhere"}]
        self.assertEqual(read_conversation(write_transcript(self.dir, SID, records, project="-shortened-1a2b")).cwd, "/Users/me/p/pawpy")

    def test_fast_read_of_a_small_file_is_the_full_read(self):
        path = write_transcript(self.dir, SID, [cli_user("p"), {"type": "custom-title", "customTitle": "mine"}])
        self.assertEqual(read_conversation_fast(path), read_conversation(path))
        self.assertIsNone(read_conversation_fast(self.dir / "missing.jsonl"))

    def test_user_prompts_of_a_missing_file_is_empty(self):
        self.assertEqual(user_prompts(self.dir / "missing.jsonl"), [])

    def test_the_last_title_of_each_kind_wins(self):
        records = [cli_user("p"), {"type": "ai-title", "aiTitle": "first"}, {"type": "ai-title", "aiTitle": "second"}]
        self.assertEqual(self.read(records).title, "second")

    def test_blank_titles_are_ignored(self):
        records = [cli_user("p"), {"type": "ai-title", "aiTitle": "kept"}, {"type": "ai-title", "aiTitle": "  "},
                   {"type": "custom-title", "customTitle": 7}]
        self.assertEqual(self.read(records).title, "kept")

    def test_long_prompt_is_truncated_in_the_title_and_the_prompt(self):
        found = self.read([cli_user("x" * 300)])
        self.assertEqual((len(found.title), len(found.prompt)), (80, 200))

    def test_no_prompt_and_no_title_is_untitled(self):
        found = self.read([cli_user("<command-name>/clear</command-name>")])
        self.assertEqual((found.title, found.prompt), ("Untitled conversation", ""))

    def test_sdk_entrypoints_are_excluded(self):
        for entrypoint in ("sdk-cli", "sdk-ts", None):
            with self.subTest(entrypoint=entrypoint):
                self.assertIsNone(self.read([cli_user("p", entrypoint=entrypoint)]))

    def test_no_user_record_is_excluded(self):
        self.assertIsNone(self.read([{"type": "ai-title", "aiTitle": "t"}]))

    def test_missing_or_relative_cwd_is_excluded(self):
        for cwd in (None, "", "relative/dir", 5):
            with self.subTest(cwd=cwd):
                self.assertIsNone(self.read([cli_user("p", cwd=cwd)]))

    def test_meta_and_command_wrapper_records_are_skipped_for_the_prompt(self):
        records = [cli_user("<local-command-caveat>x</local-command-caveat>", isMeta=True),
                   cli_user("caveat that is not flagged", isMeta=True),
                   cli_user("  <command-name>/model</command-name>"), cli_user("  the real\n\n prompt  ")]
        self.assertEqual(self.read(records).prompt, "the real prompt")

    def test_list_content_uses_the_first_text_block(self):
        content = [{"type": "tool_result", "content": "x"}, {"type": "text", "text": "from a block"}]
        self.assertEqual(self.read([cli_user(content)]).prompt, "from a block")

    def test_user_records_without_text_are_skipped(self):
        records = [cli_user([{"type": "tool_result", "content": "x"}]), cli_user(None), cli_user(7), cli_user("later")]
        self.assertEqual(self.read(records).prompt, "later")

    def test_a_non_object_message_is_skipped(self):
        records = [cli_user("x", message="plain string"), cli_user("x", message=None), cli_user("later")]
        self.assertEqual(self.read(records).prompt, "later")

    def test_corrupt_lines_are_skipped(self):
        found = self.read(['{"type":"user", broken', cli_user("p"), '{"type":"ai-title", oops', "[1,2]"])
        self.assertEqual(found.prompt, "p")

    def test_absurdly_nested_json_is_skipped(self):
        found = self.read(["[" * 200000 + '"type":"user"', cli_user("p")])
        self.assertEqual(found.prompt, "p")

    def test_a_nested_user_type_is_not_a_user_record(self):
        nested = {"type": "attachment", "attachment": {"type": "user", "entrypoint": "sdk-cli"}}
        self.assertEqual(self.read([nested, cli_user("p")]).prompt, "p")

    def test_quoted_user_json_in_text_is_not_a_user_record(self):
        quoted = {"type": "assistant", "message": {"content": '{"type":"user","entrypoint":"sdk-cli"}'}}
        self.assertEqual(self.read([cli_user("p"), quoted]).title, "p")

    def test_unreadable_path_is_none(self):
        self.assertIsNone(read_conversation(self.dir / "missing.jsonl"))
        self.assertIsNone(read_conversation(self.dir))

    def test_invalid_utf8_does_not_break_the_read(self):
        path = self.dir / f"{SID}.jsonl"
        path.write_bytes(b'\xff\xfe junk\n{"type":"user","entrypoint":"cli","cwd":"/a","message":{"content":"ok"}}\n')
        self.assertEqual(read_conversation(path).prompt, "ok")


class EndedTasksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def ended(self, records, **options):
        return ended_tasks(write_transcript(self.dir, SID, records), **options)

    def test_names_the_tasks_whose_end_notice_the_transcript_holds(self):
        records = [cli_user("go"), end_notice("b1"), end_notice("b2", "failed"), end_notice("b3", "stopped")]
        self.assertEqual(self.ended(records), {"b1", "b2", "b3"})

    def test_only_a_background_task_end_notice_counts(self):
        prompt = {"type": "queue-operation", "operation": "enqueue", "content": "run the tests"}
        quoted = {"type": "user", "message": {"content": "<task-id>b3</task-id> <status>completed</status>"}}
        monitor_event = dict(end_notice("b4"), content="<task-notification>\n<task-id>b4</task-id>\n</task-notification>")
        removed = {"type": "queue-operation", "operation": "remove"}
        self.assertEqual(self.ended([prompt, quoted, monitor_event, removed, end_notice("b1")]), {"b1"})

    def test_a_line_that_does_not_parse_does_not_hide_the_notices_around_it(self):
        # a queue-operation line that fails to parse (Claude mid-write) is skipped, not fatal to the scan
        for broken in ('{"type":"queue-operation","operation":"enqueue","content":"<task-notif', '[{"type":"queue-operation"}]'):
            with self.subTest(broken=broken):
                self.assertEqual(self.ended([end_notice("b1"), broken, end_notice("b2")]), {"b1", "b2"})

    def test_reads_only_the_last_tail_bytes(self):
        filler = [{"type": "assistant", "message": {"content": "x" * 200}}] * 20
        path = write_transcript(self.dir, SID, [end_notice("old")] + filler + [end_notice("new")])
        self.assertEqual(ended_tasks(path, tail=2048), {"new"})
        self.assertEqual(ended_tasks(path), {"old", "new"})

    def test_a_missing_or_unreadable_file_names_nothing(self):
        self.assertEqual(ended_tasks(self.dir / "missing.jsonl"), set())
        self.assertEqual(ended_tasks(self.dir), set())


class IsSessionIdTest(unittest.TestCase):
    def test_accepts_a_lowercase_uuid(self):
        self.assertTrue(is_session_id(SID))

    def test_rejects_everything_else(self):
        for text in (SID.upper(), "../x", "", SID + "\n", SID[:-1], "x" * 36, None, 5, SID + "/.."):
            with self.subTest(text=text):
                self.assertFalse(is_session_id(text))


if __name__ == "__main__":
    unittest.main()
