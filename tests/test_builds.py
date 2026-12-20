import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.builds import LAUNCHER_ENV, name_launcher, track_build
from claude_projects.status_store import StatusStore

LAUNCHER = "38185197-ecb0-41dd-9ec7-1703134e950f"
BUILD = "9b0d2c51-5f4e-4f55-8a53-0c0e2a7f1d11"
OWN_ID = "6c1f0a0e-2b7d-4d0c-9a39-8f2f3c1d5e77"


def event(name, session_id=BUILD, **fields):
    return dict({"hook_event_name": name, "session_id": session_id, "cwd": "/work/background-work-rows"}, **fields)


class NameLauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_file = Path(self.tmp.name) / "env.sh"
        self.env_file.write_text("export KEPT=1\n")
        self.env = {"CLAUDE_ENV_FILE": str(self.env_file)}

    def tearDown(self):
        self.tmp.cleanup()

    def test_writes_nothing_without_an_env_file_a_session_start_or_a_session_id_that_is_safe_to_source(self):
        cases = {"no env file": (event("SessionStart", OWN_ID), {}),
                 "not a session start": (event("UserPromptSubmit", OWN_ID), self.env),
                 "no session id": ({"hook_event_name": "SessionStart"}, self.env),
                 "not a session id": (event("SessionStart", "x; touch y"), self.env),
                 "upper case": (event("SessionStart", OWN_ID.upper()), self.env)}
        for name, (payload, env) in cases.items():
            with self.subTest(name):
                name_launcher(payload, env)
                self.assertEqual(self.env_file.read_text(), "export KEPT=1\n")
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ["env.sh"])

    def test_an_env_file_it_cannot_write_is_not_an_error(self):
        name_launcher(event("SessionStart", OWN_ID), {"CLAUDE_ENV_FILE": str(Path(self.tmp.name) / "missing" / "env.sh")})


class TrackBuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = StatusStore(Path(self.tmp.name))
        self.env = {LAUNCHER_ENV: LAUNCHER}
        self.builds = self.store.child("builds").child(LAUNCHER)

    def tearDown(self):
        self.tmp.cleanup()

    def files(self):
        return sorted(str(path.relative_to(self.tmp.name)) for path in Path(self.tmp.name).rglob("*.json"))

    def test_files_a_build_under_its_launcher_at_session_start_and_removes_it_at_session_end(self):
        with mock.patch("claude_projects.builds.time") as clock:
            clock.time.return_value = 100.0
            track_build(event("SessionStart", source="startup"), self.env, self.store)
            record = self.builds.read(BUILD)
            self.assertEqual((record["type"], record["description"], record["started"]), ("build", "background-work-rows", 100.0))
            self.assertEqual(self.files(), [f"builds/{LAUNCHER}/{BUILD}.json"])  # the launcher's own record and folder stay out of it
            clock.time.return_value = 300.0
            track_build(event("SessionStart", source="compact"), self.env, self.store)
            self.assertEqual(self.builds.read(BUILD)["started"], 100.0)
        for name in ("UserPromptSubmit", "Stop", "PostToolUse"):
            track_build(event(name), self.env, self.store)
        self.assertEqual(sorted(self.builds.records()), [BUILD])
        track_build(event("SessionEnd"), self.env, self.store)
        self.assertEqual(self.files(), [])

    def test_a_working_folder_that_is_not_text_gives_no_description(self):
        for cwd in (None, 7, ""):
            with self.subTest(cwd=cwd):
                track_build(event("SessionStart", cwd=cwd), self.env, self.store)
                self.assertEqual(self.builds.read(BUILD)["description"], "")

    def test_a_run_that_names_no_launcher_or_is_no_session_is_not_filed(self):
        cases = {"no launcher": ({}, event("SessionStart")),
                 "launcher is not a session id": ({LAUNCHER_ENV: "../escape"}, event("SessionStart")),
                 "launcher in upper case": ({LAUNCHER_ENV: LAUNCHER.upper()}, event("SessionStart")),
                 "run has no session id": (self.env, {"hook_event_name": "SessionStart"}),
                 "run id is not a session id": (self.env, event("SessionStart", "c-headless"))}
        for name, (env, payload) in cases.items():
            with self.subTest(name):
                track_build(payload, env, self.store)
                self.assertEqual(list(Path(self.tmp.name).rglob("*")), [])

    def test_a_store_it_cannot_write_is_not_an_error(self):
        blocker = Path(self.tmp.name) / "a-file"
        blocker.write_text("")
        track_build(event("SessionStart"), self.env, StatusStore(blocker / "status"))


if __name__ == "__main__":
    unittest.main()
