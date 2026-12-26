import io
import json
import os
import subprocess
import tempfile
from contextlib import redirect_stderr, redirect_stdout
import unittest
from pathlib import Path

from claude_projects.local_core import LocalCore, LocalPaths
from claude_projects.pane_snapshot import build_snapshot, print_history, resume_command, write_cache
from claude_projects.parked import ParkStore, cli_unpark
from claude_projects.pins import PinStore
from claude_projects.seen_store import SeenStore
from claude_projects.session_details import Details
from claude_projects.status_store import StatusStore
from tests.support import cli_user, write_transcript

LIVE = "11111111-1111-4111-8111-111111111111"
PINNED = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"
ENDED_PID = 999  # no registry file and never alive: the process Fudge asked to close
HEADLESS_PID = 4343


class SnapshotHome(unittest.TestCase):
    """A home of its own, with one open conversation, one pinned and one more. It has no tests."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        work = base / "webapp"
        work.mkdir()
        self.paths = LocalPaths(registry=base / "sessions", projects=base / "projects", status=base / "status",
                                pins=base / "pins.json", usage=base / "usage.json", home=str(base),
                                seen=base / "seen", parked=base / "parked")  # parked rows delete records: never the real ones
        self.paths.registry.mkdir()
        (self.paths.registry / "4242.json").write_text(json.dumps({"pid": 4242, "sessionId": LIVE, "cwd": str(work),
                                                                   "kind": "interactive", "status": "idle"}))
        for session_id, title in ((LIVE, "Fix login"), (PINNED, "Old checkout bug"), (OTHER, "Unrelated")):
            write_transcript(self.paths.projects, session_id, [cli_user("p", cwd=str(work)), {"type": "ai-title", "aiTitle": title}])
        PinStore(self.paths.pins).set(PINNED, True)

    def tearDown(self):
        self.tmp.cleanup()


class BuildSnapshotTest(SnapshotHome):
    def test_open_sessions_and_pinned_conversations_with_their_titles(self):
        snapshot = build_snapshot(self.paths, alive=lambda pid: pid == 4242)
        rows = [(s["name"], s["status"], "seen" in s) for p in snapshot["projects"] for s in p["sessions"]]
        self.assertEqual(rows, [("Fix login", "idle", True), ("Old checkout bug", "closed", False)])
        self.assertIn("usage", snapshot)
        self.assertIs(snapshot["can_park"], True)

    def test_a_finished_row_carries_your_last_look_and_a_busy_one_does_not(self):
        SeenStore(self.paths.seen, clock=lambda: 100.0).mark(LIVE)
        entry = self.paths.registry / "4242.json"
        for registry_status, expected in (("idle", ("done", 100.0)), ("busy", ("working", None))):
            with self.subTest(registry_status=registry_status):
                changed = {"status": registry_status, "statusUpdatedAt": 200_000}
                entry.write_text(json.dumps(dict(json.loads(entry.read_text()), **changed)))
                row = build_snapshot(self.paths, alive=lambda pid: pid == 4242)["projects"][0]["sessions"][0]
                self.assertEqual((row["status"], row.get("seen")), expected)

    def test_reads_only_the_transcripts_it_needs(self):
        read = []
        build_snapshot(self.paths, alive=lambda pid: pid == 4242, reader=lambda path: read.append(Path(path).stem))
        self.assertEqual(sorted(read), sorted([LIVE, PINNED]))


class ParkedRowsTest(SnapshotHome):
    def seen_at(self, conversation_id, at):
        SeenStore(self.paths.seen, clock=lambda: at).mark(conversation_id)

    def park(self, conversation_id, name, since, pid=ENDED_PID):
        self.seen_at(conversation_id, 100.0)
        details = Details(name, "done", str(Path(self.tmp.name) / "webapp"), since)
        ParkStore(self.paths.parked).mark(conversation_id, details, pid)

    def rows(self):
        snapshot = build_snapshot(self.paths, alive=lambda pid: pid in (4242, HEADLESS_PID))
        return [row for project in snapshot["projects"] for row in project["sessions"]]

    def test_parked_conversations_stay_under_their_project_newest_first_and_once_when_pinned(self):
        self.park(PINNED, "Old checkout bug", 200.0)
        self.park(OTHER, "Unrelated", 300.5)  # newer, though its file name sorts second
        rows = self.rows()
        self.assertEqual([(row["id"], row["pinned"]) for row in rows[1:]], [(OTHER, False), (PINNED, True)])
        self.assertEqual(rows[1], {"id": OTHER, "conversation": OTHER, "name": "Unrelated", "status": "closed", "parked": True,
                                   "pinned": False, "since": 300.5, "updated": 300, "order": 10_000, "agents": [],
                                   "seen": 100.0})

    def test_a_parked_conversation_seen_after_it_finished_stays_listed_with_its_record(self):
        self.park(OTHER, "Unrelated", 200.0)
        self.seen_at(OTHER, 250.0)
        rows = self.rows()
        self.assertEqual([(row["id"], row.get("parked")) for row in rows], [(LIVE, None), (OTHER, True), (PINNED, None)])
        self.assertEqual((rows[1]["since"], rows[1]["seen"]), (200.0, 250.0))  # looked at since it finished
        self.assertEqual([path.stem for path in self.paths.parked.iterdir()], [OTHER])

    def test_a_parked_conversation_opened_again_in_another_process_loses_its_record_for_good(self):
        self.park(LIVE, "Fix login", 200.0)
        self.assertEqual([(row["id"], row["status"]) for row in self.rows()], [(LIVE, "idle"), (PINNED, "closed")])
        self.assertEqual(list(self.paths.parked.iterdir()), [])
        (self.paths.registry / "4242.json").unlink()  # that process ends too
        self.assertEqual([row["id"] for row in self.rows()], [PINNED])

    def test_a_parked_record_stays_while_the_process_asked_to_close_is_still_open(self):
        self.park(LIVE, "Fix login", 200.0, pid=4242)
        self.assertEqual([(row["id"], row["status"]) for row in self.rows()], [(LIVE, "idle"), (PINNED, "closed")])
        self.assertEqual([path.stem for path in self.paths.parked.iterdir()], [LIVE])

    def test_a_headless_run_on_a_parked_conversation_does_not_end_its_record(self):
        self.park(OTHER, "Unrelated", 200.0)
        headless = {"pid": HEADLESS_PID, "sessionId": OTHER, "kind": "interactive", "entrypoint": "sdk-cli"}
        (self.paths.registry / f"{HEADLESS_PID}.json").write_text(json.dumps(headless))
        self.assertEqual([row["id"] for row in self.rows()], [LIVE, OTHER, PINNED])
        self.assertEqual([path.stem for path in self.paths.parked.iterdir()], [OTHER])

    def test_a_malformed_parked_record_is_deleted_and_shows_no_row(self):
        self.seen_at(OTHER, 0.0)  # so only its shape can keep a record out
        bare = {"since": 200.0, "name": "Unrelated", "project_dir": "/p"}
        good = dict(bare, pid=ENDED_PID)
        malformed = [{"name": "Unrelated", "project_dir": "/p", "pid": ENDED_PID}, dict(good, since="200"),
                     dict(good, since=True), dict(good, since=float("inf")), dict(good, name=5),
                     dict(good, project_dir=None), bare, dict(good, pid="999"), dict(good, pid=True)]
        record = self.paths.parked / f"{OTHER}.json"
        self.paths.parked.mkdir()
        for saved in malformed:
            with self.subTest(saved=saved):
                record.write_text(json.dumps(saved))
                self.assertEqual([row["id"] for row in self.rows()], [LIVE, PINNED])
                self.assertFalse(record.exists())

    def test_a_file_that_is_not_named_for_a_conversation_is_left_alone(self):
        stray = self.paths.parked / "my notes.json"
        stray.parent.mkdir()
        stray.write_text("{}")
        self.assertEqual([row["id"] for row in self.rows()], [LIVE, PINNED])
        self.assertTrue(stray.exists())

    def unpark(self, conversation_id):
        return cli_unpark(conversation_id, ParkStore(self.paths.parked))

    def files(self):
        return {path: path.read_bytes() for path in Path(self.tmp.name).rglob("*") if path.is_file()}

    def test_a_parked_row_taken_off_the_list_loses_its_record_and_nothing_else(self):
        self.park(OTHER, "Unrelated", 200.0)
        StatusStore(self.paths.status).write(OTHER, {"status": "idle"})
        before = self.files()
        self.assertEqual(self.unpark(OTHER), 0)
        del before[self.paths.parked / f"{OTHER}.json"]
        self.assertEqual(self.files(), before)
        self.assertEqual([row["id"] for row in self.rows()], [LIVE, PINNED])
        alive = lambda pid: pid == 4242
        self.assertEqual([row["id"] for row in LocalCore(self.paths, alive=alive).history()["conversations"]], [OTHER])
        self.assertTrue(resume_command(OTHER, self.paths, alive=alive)[0].endswith(f" && claude --resume {OTHER}"))

    def test_a_pinned_conversation_taken_off_the_list_stays_as_a_plain_pinned_row(self):
        self.park(PINNED, "Old checkout bug", 200.0)
        self.unpark(PINNED)
        row = self.rows()[1]
        self.assertEqual((row["id"], row["status"], row["pinned"], row.get("parked")), (PINNED, "closed", True, None))

    def test_unpark_refuses_what_is_no_conversation_id_and_accepts_a_record_already_gone(self):
        self.park(OTHER, "Unrelated", 200.0)
        before, errors = self.files(), io.StringIO()
        with redirect_stderr(errors):
            self.assertEqual(self.unpark(f"../seen/{OTHER}"), 1)  # as a path this would delete the last look
        self.assertEqual(errors.getvalue(), "usage: fudge --unpark <conversation id>\n")
        self.assertEqual(self.files(), before)
        self.assertEqual(self.unpark(PINNED), 0)  # it has no record


class ResumeCommandTest(SnapshotHome):
    def resume(self, session_id):
        return resume_command(session_id, self.paths, alive=lambda pid: pid == 4242)

    def test_the_command_to_resume_a_closed_conversation_in_its_folder(self):
        command, problem = self.resume(PINNED)
        self.assertEqual(problem, "")
        self.assertTrue(command.startswith("cd ") and command.endswith(f" && claude --resume {PINNED}"))

    def test_open_unknown_or_malformed_conversations_are_refused(self):
        self.assertEqual(self.resume(LIVE), ("", "That conversation is already open."))
        self.assertEqual(self.resume("44444444-4444-4444-8444-444444444444"), ("", "Can't find that conversation."))
        self.assertEqual(self.resume("../x"), ("", "Can't find that conversation."))


class PrintHistoryTest(SnapshotHome):
    def test_older_conversations_leave_out_open_and_pinned_ones_and_are_cached_for_other_sessions(self):
        path, out = Path(self.tmp.name) / "pane-history.json", io.StringIO()
        with redirect_stdout(out):
            print_history(LocalCore(self.paths, alive=lambda pid: pid == 4242), path)
        printed = json.loads(out.getvalue())
        self.assertEqual([(row["id"], row["title"]) for row in printed["conversations"]], [(OTHER, "Unrelated")])
        self.assertEqual(json.loads(path.read_text())["conversations"], printed["conversations"])


class MovedConversationTest(SnapshotHome):
    """PINNED was open in a terminal, then moved to the background as NEW; its process stays in its tab, idle."""

    def move(self):
        moved = {"type": "continued-in", "sessionId": PINNED, "continuedInSessionId": OTHER}
        write_transcript(self.paths.projects, PINNED, [cli_user("p", cwd=self.tmp.name), moved])
        (self.paths.registry / "4243.json").write_text(json.dumps({"sessionId": PINNED, "cwd": self.tmp.name,
                                                                   "kind": "interactive", "status": "idle",
                                                                   "parkedJobId": "33333333"}))
        (self.paths.registry / "4244.json").write_text(json.dumps({"sessionId": OTHER, "cwd": self.tmp.name, "jobId": "33333333",
                                                                   "kind": "bg", "entrypoint": "cli", "status": "busy"}))

    def rows(self, *alive):
        snapshot = build_snapshot(self.paths, alive=lambda pid: pid in alive)
        return sorted((s["conversation"], s["status"], s["pinned"]) for p in snapshot["projects"] for s in p["sessions"])

    def test_while_it_runs_the_command_for_it_attaches_and_never_resumes(self):
        self.move()
        command = resume_command(OTHER, self.paths, alive=lambda pid: True)
        self.assertEqual(command, ("command claude attach 33333333", ""))

    def test_one_pinned_row_for_it_with_its_live_state_and_one_closed_once_it_is_gone(self):
        self.move()
        self.assertEqual(self.rows(4243, 4244), [(OTHER, "working", True)])
        self.assertEqual(self.rows(), [(OTHER, "closed", True)])

    def test_only_the_row_showing_a_background_conversation_says_it_is_one(self):
        self.move()
        projects = build_snapshot(self.paths, alive=lambda pid: True)["projects"]
        flags = {row["conversation"]: row.get("background") for project in projects for row in project["sessions"]}
        self.assertEqual(flags, {LIVE: None, OTHER: True})


class UnparkScriptTest(unittest.TestCase):
    """End to end: the real `fudge` script, in a home of its own, run as the pane runs it."""

    def fudge(self, home, *args):
        script = Path(__file__).resolve().parent.parent / "fudge"
        return subprocess.run(["/usr/bin/python3", str(script), *args], env={"HOME": home, "PATH": os.environ["PATH"]},
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)

    def rows(self, home):
        projects = json.loads(self.fudge(home, "--json").stdout)["projects"]
        return [row for project in projects for row in project["sessions"]]

    def listed(self, home):
        return [row["conversation"] for row in self.rows(home)]

    def hook(self, home, event, **fields):
        script = Path(__file__).resolve().parent.parent / "record_status.py"
        payload = json.dumps(dict(fields, hook_event_name=event, session_id=LIVE, cwd=home))
        subprocess.run(["/usr/bin/python3", str(script)], env={"HOME": home, "PATH": os.environ["PATH"]},
                       input=payload, capture_output=True, text=True, timeout=30, check=True)

    def test_a_turn_ended_with_a_shell_running_lists_as_background_with_that_shell(self):
        with tempfile.TemporaryDirectory() as home:
            sessions = Path(home) / ".claude" / "sessions"
            sessions.mkdir(parents=True)
            entry = {"sessionId": LIVE, "status": "shell"}  # under this process: alive, and nothing here signals it
            (sessions / f"{os.getpid()}.json").write_text(json.dumps(entry))
            self.hook(home, "PostToolUse", tool_name="Bash", tool_response={"backgroundTaskId": "b1"})
            task = {"id": "b1", "status": "running", "description": "npm test"}
            self.hook(home, "Stop", background_tasks=[task])  # the hook's own record now says idle
            [row] = self.rows(home)
            self.assertEqual((row["status"], [shell["description"] for shell in row["agents"]]), ("background", ["npm test"]))

    def test_unpark_takes_a_parked_row_off_the_list(self):
        with tempfile.TemporaryDirectory() as home:
            parked = ParkStore(Path(home) / ".cache" / "claude-projects" / "parked")
            parked.mark(OTHER, Details("Unrelated", "done", home, 200.0), ENDED_PID)
            self.assertEqual(self.listed(home), [OTHER])
            self.assertEqual(self.fudge(home, "--unpark", OTHER).returncode, 0)
            self.assertEqual(self.listed(home), [])

    def test_park_is_routed_to_parking_which_finds_nothing_open_in_an_empty_home(self):
        with tempfile.TemporaryDirectory() as home:
            ran = self.fudge(home, "--park", OTHER, "0")
            self.assertEqual((ran.returncode, ran.stderr.strip()), (1, "That conversation isn't open."))


class WriteCacheTest(unittest.TestCase):
    def test_stamps_the_time_and_replaces_the_file_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pane-state.json"
            write_cache({"projects": []}, path, clock=lambda: 1234.5)
            self.assertEqual(json.loads(path.read_text()), {"at": 1234.5, "projects": []})
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["pane-state.json"])


if __name__ == "__main__":
    unittest.main()
