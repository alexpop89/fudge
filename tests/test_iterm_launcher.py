import shlex
import subprocess
import unittest

from claude_projects.iterm_launcher import ItermLauncher, LaunchFailed, resume_command
from tests.support import FakeSession, FakeTab, FakeTabFactory

SID = "38185197-ecb0-41dd-9ec7-1703134e950f"


class ResumeCommandTest(unittest.TestCase):
    def test_plain_command_ends_with_return(self):
        self.assertEqual(resume_command("/Users/me/p/pawpy", SID), f"cd /Users/me/p/pawpy && claude --resume {SID}\r")

    def test_hostile_folder_names_stay_one_quoted_word(self):
        for cwd in ("/Users/me/my project", "/tmp/it's", "/tmp/$(touch pwned)", "/tmp/`x`; rm -rf ~", "/tmp/a\nb"):
            with self.subTest(cwd=cwd):
                command = resume_command(cwd, SID)
                self.assertTrue(command.endswith("\r"))
                self.assertEqual(shlex.split(command[:-1])[:2], ["cd", cwd])

    def test_the_shell_sees_the_exact_folder(self):
        cwd = "/tmp/it's $(echo no) here"
        quoted = resume_command(cwd, SID).split(" && ")[0][len("cd "):]
        self.assertEqual(subprocess.run(f"printf %s {quoted}", shell=True, capture_output=True, text=True).stdout, cwd)


class ItermLauncherTest(unittest.IsolatedAsyncioTestCase):
    async def test_opens_one_tab_types_the_command_once_and_selects_it(self):
        session = FakeSession("S-NEW")
        factory = FakeTabFactory(session)
        await ItermLauncher(factory).open("/Users/me/p", SID)
        self.assertEqual(factory.calls, 1)
        self.assertEqual(session.sent, [(resume_command("/Users/me/p", SID), True)])
        self.assertEqual(session.activations, [(True, True)])

    async def test_attaches_with_a_command_no_alias_can_turn_into_a_new_session(self):
        session = FakeSession("S-NEW")
        await ItermLauncher(FakeTabFactory(session)).attach("38185197")
        self.assertEqual(session.sent, [("command claude attach 38185197\r", True)])

    async def test_no_tab_is_a_launch_failure(self):
        with self.assertRaises(LaunchFailed):
            await ItermLauncher(FakeTabFactory(returns_tab=False)).open("/p", SID)

    async def test_a_tab_without_a_session_is_a_launch_failure(self):
        async def empty_tab():
            return FakeTab()

        with self.assertRaises(LaunchFailed):
            await ItermLauncher(empty_tab).open("/p", SID)

    async def test_any_iterm_error_becomes_a_launch_failure(self):
        class Boom(Exception):
            pass

        async def failing():
            raise Boom("CreateTabException")

        with self.assertRaises(LaunchFailed), self.assertLogs(level="WARNING"):
            await ItermLauncher(failing).open("/p", SID)


if __name__ == "__main__":
    unittest.main()
