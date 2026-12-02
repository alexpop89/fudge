import unittest

from claude_projects.waiting_alerts import WaitingAlerts


def state(**statuses):
    sessions = [{"id": sid, "name": f"{sid} chat", "status": status} for sid, status in statuses.items()]
    return {"projects": [{"label": "airsim", "sessions": sessions}]}


class RecordingNotify:
    def __init__(self):
        self.posted = []

    async def __call__(self, session_id, message):
        self.posted.append((session_id, message))


class WaitingAlertsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.notify = RecordingNotify()
        self.alerts = WaitingAlerts(self.notify)

    async def test_sessions_already_waiting_when_the_script_starts_stay_quiet(self):
        await self.alerts.update(state(a="waiting"))
        self.assertEqual(self.notify.posted, [])

    async def test_notifies_once_when_a_session_starts_waiting(self):
        await self.alerts.update(state(a="working"))
        await self.alerts.update(state(a="waiting"))
        await self.alerts.update(state(a="waiting"))
        self.assertEqual(self.notify.posted, [("a", "Claude needs you: a chat (airsim)")])

    async def test_waiting_again_after_an_answer_notifies_again(self):
        for status in ("working", "waiting", "working", "waiting"):
            await self.alerts.update(state(a=status))
        self.assertEqual(len(self.notify.posted), 2)

    async def test_names_cannot_smuggle_escape_sequences(self):
        await self.alerts.update(state(a="idle"))
        sneaky = {"projects": [{"label": "x", "sessions": [{"id": "a", "name": "ok\x07\x1b]9;pwned", "status": "waiting"}]}]}
        await self.alerts.update(sneaky)
        self.assertNotRegex(self.notify.posted[0][1], "[\x00-\x1f]")

    async def test_a_failed_notification_is_not_retried_every_poll(self):
        async def broken(session_id, message):
            raise RuntimeError("session closed")
        alerts = WaitingAlerts(broken)
        await alerts.update(state(a="idle"))
        with self.assertRaises(RuntimeError):
            await alerts.update(state(a="waiting"))
        await alerts.update(state(a="waiting"))  # no second attempt, so no second error


if __name__ == "__main__":
    unittest.main()
