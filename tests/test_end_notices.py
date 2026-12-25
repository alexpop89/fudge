import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from claude_projects.end_notices import Notice, forget_finished, last_notices
from claude_projects.status_store import StatusStore
from tests.support import SID, cli_user, end_notice, iso_time, write_transcript

UPDATED = datetime(2026, 12, 24, 23, 6, 20, tzinfo=timezone.utc).timestamp()
BEFORE, AFTER, LATER = (iso_time(UPDATED + seconds) for seconds in (-60, 60, 120))
PARKED = {"parked": True}  # an agent that stopped to wait for its own command


class LastNoticesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def ended(self, records, **options):
        return set(last_notices(write_transcript(self.dir, SID, records), **options))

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
        self.assertEqual(set(last_notices(path, tail=2048)), {"new"})
        self.assertEqual(set(last_notices(path)), {"old", "new"})

    def test_a_missing_or_unreadable_file_names_nothing(self):
        self.assertEqual(last_notices(self.dir / "missing.jsonl"), {})
        self.assertEqual(last_notices(self.dir), {})

    def test_a_task_has_the_last_notice_written_for_it_with_its_status_and_time(self):
        # a stopped agent that is continued gets another notice for the same task later on
        at = datetime(2026, 12, 24, 23, 6, 20, 499000, tzinfo=timezone.utc).timestamp()
        records = [end_notice("a1", "killed"), end_notice("a1", "completed", timestamp="2026-12-24T23:06:20.499Z")]
        self.assertEqual(last_notices(write_transcript(self.dir, SID, records)), {"a1": Notice("completed", at)})

    def test_a_time_that_does_not_read_is_none(self):
        for stamp in ("yesterday", "2026-12-24T23:06:20.499", "", 5, None):
            with self.subTest(stamp=stamp):
                records = [end_notice("a1", "killed", timestamp=stamp)]
                self.assertEqual(last_notices(write_transcript(self.dir, SID, records)), {"a1": Notice("killed", None)})
        absent = end_notice("a1", "killed")
        del absent["timestamp"]
        self.assertEqual(last_notices(write_transcript(self.dir, SID, [absent])), {"a1": Notice("killed", None)})


class ForgetFinishedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.agents = StatusStore(self.dir / "agents")

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, name, kind="shell", store=None, **fields):
        (store or self.agents).write(name, dict({"type": kind, "started": 1.0}, **fields))

    def test_forgets_the_shells_whose_end_the_transcript_records_and_nothing_else(self):
        # a shell row ends on the transcript's own end notice, whatever else the session still runs
        transcript = str(write_transcript(self.dir, SID, [end_notice("b1"), end_notice("a1")]))
        for name, kind in (("b1", "shell"), ("b2", "shell"), ("a1", "Explore")):
            self.record(name, kind, transcript=transcript)
        forget_finished(self.agents)
        self.assertEqual(sorted(self.agents.records()), ["a1", "b2"])

    def test_a_shell_whose_transcript_cannot_be_read_is_kept(self):
        for fields in ({}, {"transcript": str(self.dir / "gone.jsonl")}, {"transcript": ""}, {"transcript": 5}, {"transcript": None}):
            with self.subTest(fields=fields):
                self.record("b1", **fields)
                forget_finished(self.agents)
                self.assertEqual(list(self.agents.records()), ["b1"])

    def test_prunes_every_folder_it_is_given_and_reads_each_transcript_once(self):
        transcript = str(write_transcript(self.dir, SID, [end_notice("b1")]))
        others = StatusStore(self.dir / "others")
        for store in (self.agents, others):
            self.record("b1", store=store, transcript=transcript)
        with mock.patch("claude_projects.end_notices.last_notices", wraps=last_notices) as read:
            forget_finished(self.agents, others)
        self.assertEqual((read.call_count, self.agents.records(), others.records()), (1, {}, {}))

    def filed(self, name, kind, **fields):
        """A record as the store left it at UPDATED, which the store itself stamps with the clock."""
        self.record(name, kind, **fields)
        path = self.dir / "agents" / f"{name}.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), updated=UPDATED)))

    def test_an_agent_ends_on_a_later_notice_unless_a_parked_one_says_completed_or_the_status_is_unknown(self):
        # Claude sends no SubagentStop for a stop, a failure or a turn limit; a parked agent reports `completed` for its wait
        cases = {
            "killed after the record": ("Explore", {}, [("killed", AFTER)], True),
            "failed after the record": ("Explore", {}, [("failed", AFTER)], True),
            "killed before the record": ("Explore", {}, [("killed", BEFORE)], False),
            "completed after the record": ("Explore", {}, [("completed", AFTER)], True),
            "completed before the record": ("Explore", {}, [("completed", BEFORE)], False),
            "completed after the record of a parked agent": ("Explore", PARKED, [("completed", AFTER)], False),
            "killed after the record of a parked agent": ("Explore", PARKED, [("killed", AFTER)], True),
            "a status nobody knows": ("Explore", {}, [("stopped", AFTER)], False),
            "killed at a time that does not read": ("Explore", {}, [("killed", "soon")], False),
            "killed, then continued and parked": ("Explore", PARKED, [("killed", AFTER), ("completed", LATER)], False),
            "a shell, whatever the notice says": ("shell", {}, [("stopped", "soon")], True),
        }
        for case, (kind, fields, notices, ends) in cases.items():
            with self.subTest(case):
                transcript = write_transcript(self.dir, SID, [end_notice("t1", status, timestamp=at) for status, at in notices])
                self.filed("t1", kind, transcript=str(transcript), **fields)
                forget_finished(self.agents)
                self.assertEqual(list(self.agents.records()), [] if ends else ["t1"])

    def test_reads_no_transcript_when_no_record_names_one(self):
        self.record("b1", transcript=None)
        self.record("a1", "Explore")
        with mock.patch("claude_projects.end_notices.last_notices") as read:
            forget_finished(self.agents, StatusStore(self.dir / "empty"))
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
