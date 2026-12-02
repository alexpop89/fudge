import unittest

from claude_projects.events import END, IDLE, WAITING, WORKING, status_for


def event(name, **fields):
    return dict(fields, hook_event_name=name)


class StatusForTest(unittest.TestCase):
    def test_lifecycle_events(self):
        cases = {"UserPromptSubmit": WORKING, "PostToolUse": WORKING, "PermissionRequest": WAITING,
                 "Stop": IDLE, "StopFailure": IDLE, "SessionEnd": END}
        for name, expected in cases.items():
            with self.subTest(event=name):
                self.assertEqual(status_for(event(name)), expected)

    def test_session_start_is_idle_for_startup_resume_and_clear(self):
        for source in ("startup", "resume", "clear", None):
            with self.subTest(source=source):
                self.assertEqual(status_for(event("SessionStart", source=source)), IDLE)

    def test_compaction_restart_keeps_the_current_status(self):
        self.assertIsNone(status_for(event("SessionStart", source="compact")))

    def test_ordinary_tool_use_is_working(self):
        self.assertEqual(status_for(event("PreToolUse", tool_name="Bash")), WORKING)

    def test_tools_that_ask_the_user_are_waiting(self):
        for tool in ("AskUserQuestion", "ExitPlanMode"):
            with self.subTest(tool=tool):
                self.assertEqual(status_for(event("PreToolUse", tool_name=tool)), WAITING)

    def test_permission_notifications_are_waiting(self):
        for kind in ("permission_prompt", "elicitation_dialog"):
            with self.subTest(kind=kind):
                self.assertEqual(status_for(event("Notification", notification_type=kind)), WAITING)

    def test_other_typed_notifications_change_nothing(self):
        for kind in ("idle_prompt", "auth_success"):
            with self.subTest(kind=kind):
                self.assertIsNone(status_for(event("Notification", notification_type=kind, message="permission")))

    def test_untyped_notifications_fall_back_to_the_message(self):
        needs_permission = event("Notification", message="Claude needs your permission to use Bash")
        self.assertEqual(status_for(needs_permission), WAITING)
        self.assertIsNone(status_for(event("Notification", message="Claude is waiting for your input")))

    def test_unmapped_events_change_nothing(self):
        for name in ("SubagentStop", "PreCompact", "SomethingNew", ""):
            with self.subTest(event=name):
                self.assertIsNone(status_for(event(name)))

    def test_payload_without_event_name(self):
        self.assertIsNone(status_for({}))


if __name__ == "__main__":
    unittest.main()
