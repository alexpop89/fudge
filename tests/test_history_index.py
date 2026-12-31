import os
import tempfile
import unittest
from pathlib import Path

from claude_projects.history_index import DirectTranscripts, HistoryIndex
from claude_projects.transcripts import Conversation
from tests.support import cli_user, folder_name, write_transcript

A = "aaaaaaaa-0000-4000-8000-000000000001"
B = "bbbbbbbb-0000-4000-8000-000000000002"


class CountingReader:
    """Reads the file text as the title; None for files that say 'skip'."""

    def __init__(self):
        self.calls = []

    def __call__(self, path):
        self.calls.append(Path(path).name)
        text = Path(path).read_text()
        return None if text == "skip" else Conversation(Path(path).stem, "/p", text, "")


class HistoryIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir, self.reader = Path(self.tmp.name), CountingReader()
        self.index = HistoryIndex(self.dir, self.reader)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, session_id, text="t", folder="proj", name=None):
        path = self.dir / folder / (name or f"{session_id}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def titles(self):
        return sorted(conversation.title for conversation, _ in self.index.entries())

    def test_lists_conversations_with_their_mtime(self):
        path = self.put(A)
        os.utime(path, (1_700_000_000, 1_700_000_000))
        [(conversation, mtime)] = self.index.entries()
        self.assertEqual((conversation.session_id, mtime), (A, 1_700_000_000))

    def test_unchanged_files_are_not_read_again(self):
        self.put(A)
        self.index.entries()
        self.index.entries()
        self.assertEqual(self.reader.calls, [f"{A}.jsonl"])

    def test_a_touched_or_resized_file_is_read_again(self):
        path = self.put(A, "old")
        self.index.entries()
        os.utime(path, (1_600_000_000, 1_600_000_000))
        self.assertEqual(self.titles(), ["old"])
        path.write_text("a longer title")
        self.assertEqual(self.titles(), ["a longer title"])
        self.assertEqual(len(self.reader.calls), 3)

    def test_deleted_files_are_dropped(self):
        path = self.put(A)
        self.put(B)
        self.assertEqual(len(self.index.entries()), 2)
        path.unlink()
        self.assertEqual([c.session_id for c, _ in self.index.entries()], [B])

    def test_only_uuid_named_files_one_folder_deep(self):
        self.put(A, name="notes.jsonl")
        self.put(A, name=f"{A}.txt")
        self.put(A, folder=f"proj/{B}/subagents")
        self.put(A, folder="", name=f"{B}.jsonl")
        self.assertEqual(self.index.entries(), [])
        self.assertEqual(self.reader.calls, [])

    def test_excluded_files_are_cached_too(self):
        self.put(A, "skip")
        self.assertEqual((self.index.entries(), self.index.entries()), ([], []))
        self.assertEqual(self.reader.calls, [f"{A}.jsonl"])

    def test_the_newest_file_wins_when_an_id_appears_in_two_folders(self):
        old, new = self.put(A, "old", folder="one"), self.put(A, "new", folder="two")
        os.utime(old, (1_600_000_000, 1_600_000_000))
        os.utime(new, (1_700_000_000, 1_700_000_000))
        self.assertEqual(self.titles(), ["new"])
        self.assertEqual(DirectTranscripts(self.dir, self.reader).get(A)[0].title, "new")

    def test_a_conversation_linked_into_another_project_is_listed_from_the_link(self):
        disk = tempfile.TemporaryDirectory()
        self.addCleanup(disk.cleanup)
        one, two = Path(disk.name) / "one", Path(disk.name) / "two"
        one.mkdir(), two.mkdir()
        for session_id, started, moved in ((A, one, two), (B, two, one)):  # both ways, whatever order folders list in
            real = write_transcript(self.dir, session_id, [cli_user("p", cwd=str(started)), cli_user("q", cwd=str(moved))], project=folder_name(started))
            (self.dir / folder_name(moved)).mkdir(exist_ok=True)
            (self.dir / folder_name(moved) / real.name).symlink_to(real)
        listed = {conversation.session_id: conversation.cwd for conversation, _ in HistoryIndex(self.dir).entries()}
        for session_id, moved in ((A, two), (B, one)):
            self.assertEqual(listed[session_id], str(moved))
            self.assertEqual(DirectTranscripts(self.dir).get(session_id)[0].cwd, str(moved))

    def test_a_missing_directory_is_empty(self):
        self.assertEqual(HistoryIndex(self.dir / "nope", self.reader).entries(), [])

    def test_a_direct_lookup_finds_nothing_for_an_id_with_glob_characters(self):
        self.put(A)
        direct = DirectTranscripts(self.dir, self.reader)
        self.assertEqual([direct.get(text) for text in ("*", f"{A[:-1]}?", f"[a]{A[1:]}")], [None, None, None])
        self.assertEqual(self.reader.calls, [])

    def test_a_dangling_link_does_not_hide_the_copy_that_is_still_there(self):
        self.put(A, folder="one")
        (self.dir / "two").mkdir()
        (self.dir / "two" / f"{A}.jsonl").symlink_to(self.dir / "gone")
        self.assertEqual(DirectTranscripts(self.dir, self.reader).get(A)[0].title, "t")


if __name__ == "__main__":
    unittest.main()
