"""record_status.py, the hook Claude Code runs on every event, when the code behind it can't be imported."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "record_status.py"


class BrokenUpdateTest(unittest.TestCase):
    def test_a_hook_that_cannot_be_imported_says_nothing_to_the_session(self):
        with tempfile.TemporaryDirectory() as folder:
            install = Path(folder)
            shutil.copy(SCRIPT, install)
            (install / "claude_projects").mkdir()
            (install / "claude_projects" / "__init__.py").touch()
            (install / "claude_projects" / "hook.py").write_text("def main(:\n")
            done = subprocess.run(["/usr/bin/python3", str(install / SCRIPT.name)], input='{"hook_event_name": "Stop"}',
                                  capture_output=True, text=True, timeout=10)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
