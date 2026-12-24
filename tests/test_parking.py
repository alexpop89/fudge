"""Parking a conversation, over temporary copies of Claude Code's files, with a recording kill and a fake ps.

Nothing here may reach the real machine: every Machine comes from `machine()`, and `this_mac` raises. The one real
process read or stopped is a `sleep` of the test's own."""
import contextlib
import fcntl
import io
import json
import os
import signal
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from claude_projects import parking
from claude_projects.local_core import UNKNOWN_CONVERSATION, LocalPaths
from claude_projects.parked import ParkStore
from claude_projects.processes import read_process
from claude_projects.resumer import NO_FOLDER
from claude_projects.seen_store import SeenStore
from claude_projects.status_store import StatusStore
from claude_projects.view_model import SessionSnapshot
from tests.support import cli_user, write_transcript

ID = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
PID = 4242
NOW, HOUR = 1_800_000_000.0, 3600.0
STARTED = "Tue Dec 22 10:00:00 2026"


class ParkingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        real = mock.patch.object(parking, "this_mac", side_effect=AssertionError("a test reached for the real machine"))
        real.start()
        self.addCleanup(real.stop)
        self.build()

    def build(self):
        """A conversation open as PID, finished since the last look, that every check accepts."""
        base = Path(tempfile.mkdtemp(dir=self.tmp.name))
        self.folder = base / "webapp"
        self.folder.mkdir()
        self.paths = LocalPaths(registry=base / "sessions", projects=base / "projects", status=base / "status",
                                pins=base / "pins.json", usage=base / "usage.json", home=str(base), seen=base / "seen",
                                parked=base / "parked")
        self.paths.registry.mkdir()
        self.signals, self.alive, self.starts, self.clock = [], {PID}, {PID: STARTED}, lambda: NOW
        self.state = "S+"  # as `ps` words a process asleep in the front of its terminal
        self.entry = {"pid": PID, "sessionId": ID, "cwd": str(self.folder), "kind": "interactive", "status": "idle",
                      "statusUpdatedAt": (NOW - 2 * HOUR) * 1000, "procStart": STARTED,
                      "startedAt": (NOW - 24 * HOUR) * 1000}
        self.register(self.entry)
        records = [cli_user("fix login", cwd=str(self.folder)), {"type": "ai-title", "aiTitle": "Fix login"}]
        self.transcript = write_transcript(self.paths.projects, ID, records)
        self.look(NOW - 3 * HOUR)
        self.record({"status": "idle", "scheduled": False})

    def register(self, entry, pid=PID):
        (self.paths.registry / f"{pid}.json").write_text(json.dumps(entry))

    def change(self, **fields):
        """Rewrites the registry entry; a field given as None is left out."""
        self.register({key: value for key, value in dict(self.entry, **fields).items() if value is not None})

    def record(self, fields):
        """The status record the hook would have written."""
        self.paths.status.mkdir(exist_ok=True)
        (self.paths.status / f"{ID}.json").write_text(json.dumps(dict({"updated": NOW - 2 * HOUR}, **fields)))

    def look(self, at, **fields):
        StatusStore(self.paths.seen).write(ID, dict(fields, at=at))

    def file_work(self, work):
        """Files a running subagent or a live `claude -p` build under the conversation, as the hook does."""
        store, row = StatusStore(self.paths.status), {"type": "Explore", "description": "look around", "started": NOW}
        if work == "subagent":
            return store.child(ID).write("a1", row)
        store.child("builds").child(ID).write(OTHER, dict(row, type="build"))
        self.alive.add(5555)
        self.register({"pid": 5555, "sessionId": OTHER, "entrypoint": "sdk-cli"}, pid=5555)

    def list_anyway(self):
        """Lists the conversation whatever the registry says now, as a list read a moment earlier would."""
        snapshot = SessionSnapshot(ID, "Fix login", str(self.folder), "", PID)
        source = mock.patch.object(parking, "RegistrySessionSource",
                                   return_value=mock.Mock(snapshots=lambda: [snapshot]))
        source.start()
        self.addCleanup(source.stop)

    def kill(self, pid, number):
        self.signals.append((pid, number, ParkStore(self.paths.parked).all()))

    def machine(self):
        return parking.Machine(paths=self.paths, alive=lambda pid: pid in self.alive, kill=self.kill,
                               process=lambda pid: (self.state, self.starts.get(pid, "")), clock=lambda: self.clock())

    def park(self, minimum=0):
        return parking.park(ID, minimum, self.machine())

    def cli(self, seconds):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            code = parking.cli_park(ID, seconds, self.machine())
        return code, errors.getvalue().strip()

    def assert_parked(self, minimum=0):
        outcome = self.park(minimum)
        self.assertEqual((outcome, [call[:2] for call in self.signals]), ("", [(PID, signal.SIGTERM)]))

    def assert_refused(self, reason, minimum=0):
        outcome = self.park(minimum)
        self.assertEqual((outcome, self.signals, ParkStore(self.paths.parked).all()), (reason, [], {}))

    def assert_lock_free(self):
        with open(self.paths.parked.with_name("park.lock"), "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises while a park still holds it

    def test_a_finished_or_seen_conversation_is_asked_to_close_once_its_record_is_written(self):
        for kind, looked in (("finished", NOW - 3 * HOUR), ("idle, already seen", NOW - HOUR)):
            with self.subTest(kind):
                self.build()
                self.look(looked)
                self.assertEqual(self.park(), "")
                [(pid, number, records)] = self.signals
                self.assertEqual((pid, number), (PID, signal.SIGTERM))
                record = records[ID]
                self.assertEqual((record["since"], record["name"], record["project_dir"], record["pid"]),
                                 (NOW - 2 * HOUR, "Fix login", str(self.folder), PID))
                self.assert_lock_free()

    def test_a_process_already_gone_at_the_signal_counts_as_parked(self):
        self.kill = mock.Mock(side_effect=ProcessLookupError)
        self.assertEqual(self.park(), "")
        self.kill.assert_called_once_with(PID, signal.SIGTERM)
        self.assertIn(ID, ParkStore(self.paths.parked).all())

    def test_refused_unless_claude_itself_says_the_conversation_is_idle(self):
        cases = (("busy", parking.NOT_IDLE), ("shell", parking.NOT_IDLE), ("waiting", parking.NOT_IDLE),
                 (None, parking.UNCONFIRMED))  # None: no status in the entry, and the hook's older record says idle
        for status, reason in cases:
            with self.subTest(status):
                self.build()
                self.change(status=status)
                self.assert_refused(reason)

    def test_refused_while_background_work_is_listed_under_the_conversation(self):
        for work in ("subagent", "build"):
            with self.subTest(work):
                self.build()
                self.file_work(work)
                self.assert_refused(parking.BACKGROUND_WORK)

    def test_refused_unless_the_status_record_says_nothing_is_scheduled(self):
        cases = (("something scheduled", {"status": "idle", "scheduled": True}, parking.SCHEDULED),
                 ("no field", {"status": "idle"}, parking.SCHEDULE_UNKNOWN), ("no record", None, parking.SCHEDULE_UNKNOWN))
        for case, fields, reason in cases:
            with self.subTest(case):
                self.build()
                (self.paths.status / f"{ID}.json").unlink()
                if fields:
                    self.record(fields)
                self.assert_refused(reason)

    def test_the_minimum_runs_from_the_finish_or_once_seen_from_your_last_look(self):
        cases = (("finished 30 minutes ago", NOW - HOUR / 2, None, parking.TOO_SOON),
                 ("finished 2 hours ago", NOW - 2 * HOUR, None, ""),
                 ("idle, looked at 30 minutes ago", NOW - 2 * HOUR, NOW - HOUR / 2, parking.TOO_SOON),
                 ("idle, looked at 2 hours ago", NOW - 2 * HOUR, NOW - 2 * HOUR, ""))
        for case, since, looked, reason in cases:
            with self.subTest(case):
                self.build()
                self.change(statusUpdatedAt=since * 1000)
                if looked:
                    self.look(since, away=since)  # as the conversation's own Fudge writes it
                    SeenStore(self.paths.seen, clock=lambda: looked).mark(ID)  # then a Seen click, which keeps `away`
                self.assert_refused(reason, HOUR) if reason else self.assert_parked(HOUR)

    def test_refused_when_the_registry_changes_after_the_details_were_read(self):
        half_written = lambda: (self.paths.registry / f"{PID}.json").write_text('{"pid": 42')
        changes = (("busy", lambda: self.change(status="busy")), ("half written", half_written),
                   ("another conversation", lambda: self.change(sessionId=OTHER)))
        for case, rewrite in changes:
            with self.subTest(case):
                self.build()
                self.clock = lambda: (rewrite(), NOW)[1]  # the age check reads the clock after the details
                self.assert_refused(parking.UNCONFIRMED)

    def test_refused_unless_the_process_is_the_one_the_registry_entry_describes(self):
        cases = (("another start time", "Tue Dec 22 10:00:01 2026", {}), ("ps says nothing", "", {}),
                 ("no procStart", STARTED, {"procStart": None}), ("neither says", "", {"procStart": ""}),
                 ("an entry naming another pid", STARTED, {"pid": 5151}))
        for case, started, entry in cases:
            with self.subTest(case):
                self.build()
                self.starts[PID] = started
                self.change(**entry)
                self.assert_refused(parking.UNCONFIRMED)

    def test_a_one_digit_day_that_ps_pads_still_matches(self):
        self.change(procStart="Thu Dec 3 09:00:00 2026")
        self.starts[PID] = "Thu Dec  3 09:00:00 2026"
        self.assert_parked()

    def test_refused_for_a_conversation_suspended_in_its_terminal(self):
        self.state = "T+"
        self.assert_refused(parking.SUSPENDED)

    def test_a_real_process_stopped_as_ctrl_z_stops_one_is_refused(self):
        child = subprocess.Popen(["/bin/sleep", "60"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)  # cleanups run last in, first out: killed, then reaped
        child.send_signal(signal.SIGSTOP)
        os.waitpid(child.pid, os.WUNTRACED)  # returns once it has stopped
        filed = subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(child.pid)], env={"TZ": "UTC0", "LC_ALL": "C"},
                               capture_output=True, text=True, check=True).stdout.strip()  # as Claude Code files it
        self.register(dict(self.entry, pid=child.pid, procStart=filed), pid=child.pid)
        self.alive = {child.pid}
        outcome = parking.park(ID, 0, replace(self.machine(), process=read_process))
        self.assertEqual((outcome, self.signals, ParkStore(self.paths.parked).all()), (parking.SUSPENDED, [], {}))

    def test_refused_when_the_process_has_moved_to_another_conversation_since_it_was_listed(self):
        self.list_anyway()
        self.change(sessionId=OTHER)  # a /clear while the other transcripts were being read
        self.assert_refused(parking.UNCONFIRMED)

    def test_refused_unless_exactly_one_open_terminal_session_has_the_conversation(self):
        for case, pids, reason in (("not open", set(), parking.NOT_OPEN), ("open twice", {PID, 5555}, parking.OPEN_TWICE)):
            with self.subTest(case):
                self.build()
                self.register(dict(self.entry, pid=5555), pid=5555)
                self.alive.clear()
                self.alive.update(pids)
                self.assert_refused(reason)

    def test_refused_for_a_session_claude_moved_to_a_background_job(self):
        self.change(parkedJobId="job-1")
        self.assert_refused(parking.UNCONFIRMED)

    def test_parked_only_where_the_entry_point_says_a_terminal_runs_it_or_says_nothing(self):
        for entrypoint, reason in (("cli", ""), ("claude-vscode", parking.UNCONFIRMED)):  # none at all: every other test
            with self.subTest(entrypoint):
                self.build()
                self.change(entrypoint=entrypoint)
                self.assert_refused(reason) if reason else self.assert_parked()

    def test_neither_a_tab_left_behind_nor_the_background_conversation_it_shows_is_parked(self):
        self.change(kind="bg", jobId="job-1")
        self.assert_refused(parking.UNCONFIRMED)  # first with no tab showing it
        self.alive.add(5555)
        self.starts[5555] = STARTED
        self.register(dict(self.entry, pid=5555, sessionId=OTHER, parkedJobId="job-1"), pid=5555)
        self.assert_refused(parking.UNCONFIRMED)
        self.assertEqual((parking.park(OTHER, 0, self.machine()), self.signals), (parking.NOT_OPEN, []))

    def test_each_finish_is_asked_to_close_once(self):
        self.assert_parked()
        self.assertEqual((self.park(), len(self.signals)), (parking.ALREADY_ASKED, 1))  # it outlived the signal
        self.change(statusUpdatedAt=(NOW - HOUR) * 1000)  # it has finished again since
        self.assertEqual((self.park(), len(self.signals)), ("", 2))

    def test_a_second_park_is_turned_away_at_once_while_one_holds_the_lock(self):
        with open(self.paths.parked.with_name("park.lock"), "a") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            self.assertEqual(self.cli("0"), (2, parking.BUSY))
        self.assertEqual((self.signals, ParkStore(self.paths.parked).all()), ([], {}))

    def test_ps_is_asked_for_the_state_and_a_start_time_in_the_words_claude_code_files(self):
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout="Ss   Wed Dec 23 00:19:47 2026    \n"))
        self.assertEqual(read_process(PID, run), ("Ss", "Wed Dec 23 00:19:47 2026"))
        self.assertEqual((run.call_args.args[0], run.call_args.kwargs["env"]),
                         (["/bin/ps", "-o", "stat=,lstart=", "-p", str(PID)], {"TZ": "UTC0", "LC_ALL": "C"}))
        for failure in (subprocess.CalledProcessError(1, "ps"), FileNotFoundError()):
            with self.subTest(failure=failure):
                self.assertEqual(read_process(PID, mock.Mock(side_effect=failure)), ("", ""))

    def test_the_command_line_exits_1_with_the_reason_and_0_once_asked(self):
        self.assertEqual(self.cli("99999999"), (1, parking.TOO_SOON))
        self.assertEqual((self.cli("3600"), len(self.signals)), ((0, ""), 1))

    def test_the_command_line_refuses_what_it_cannot_use_before_asking_for_a_machine(self):
        for conversation, seconds in (("../x", "0"), (ID, "soon"), (ID, "-1"), (ID, "nan"), (ID, "inf")):
            with self.subTest(conversation=conversation, seconds=seconds):
                with contextlib.redirect_stderr(io.StringIO()) as errors:
                    code = parking.cli_park(conversation, seconds)  # no machine: asking for this Mac's would raise
                self.assertEqual((code, errors.getvalue().strip(), self.signals), (1, parking.USAGE, []))

    def test_without_a_machine_the_command_line_asks_for_this_macs(self):
        with self.assertRaisesRegex(AssertionError, "real machine"):
            parking.cli_park(ID, "0")

    def test_an_idle_conversation_is_not_parked_by_itself_until_its_pane_saw_you_leave(self):
        cases = (("no away", {}, {}), ("away from an earlier process", {"away": NOW - 48 * HOUR}, {}),
                 ("an entry with no start", {"away": NOW - 2 * HOUR}, {"startedAt": None}))
        for case, look, entry in cases:
            with self.subTest(case):
                self.build()
                self.change(statusUpdatedAt=(NOW - 3 * HOUR) * 1000, **entry)
                self.look(NOW - 2 * HOUR, **look)
                self.assert_refused(parking.LOOK_UNKNOWN, HOUR)

    def test_refused_when_the_conversation_could_not_be_opened_again(self):
        for gone, reason in (("folder", NO_FOLDER), ("transcript", UNKNOWN_CONVERSATION)):
            with self.subTest(gone):
                self.build()
                if gone == "folder":
                    self.folder.rmdir()
                else:
                    self.transcript.unlink()
                self.assert_refused(reason)

    def test_a_mark_over_a_garbled_look_still_records_it(self):
        (self.paths.seen / f"{ID}.json").write_text("[1]")
        SeenStore(self.paths.seen, clock=lambda: NOW).mark(ID)
        self.assertEqual(SeenStore(self.paths.seen, clock=lambda: 0.0).last_seen(ID), NOW)


if __name__ == "__main__":
    unittest.main()
