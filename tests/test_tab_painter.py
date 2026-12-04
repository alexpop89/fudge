import unittest

from claude_projects.tab_painter import TabPainter, conversations_of, statuses_of


class RecordingPaint:
    def __init__(self):
        self.calls = []

    async def __call__(self, session_id, on):
        self.calls.append((session_id, on))


class TabPainterTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.paint = RecordingPaint()
        self.painter = TabPainter(self.paint)

    async def test_first_update_paints_every_claude_tab_once(self):
        await self.painter.update({"a": "waiting", "b": "working", "c": "done"})
        self.assertEqual(sorted(self.paint.calls, key=str), [("a", "waiting"), ("b", None), ("c", "done")])

    async def test_later_updates_paint_only_changes(self):
        await self.painter.update({"a": "waiting", "b": "working"})
        self.paint.calls.clear()
        await self.painter.update({"a": "working", "b": "waiting"})
        await self.painter.update({"a": "working", "b": "waiting"})
        self.assertEqual(sorted(self.paint.calls, key=str), [("a", None), ("b", "waiting")])

    async def test_waiting_turning_into_done_repaints(self):
        await self.painter.update({"a": "waiting"})
        await self.painter.update({"a": "done"})
        await self.painter.update({"a": "idle"})
        self.assertEqual(self.paint.calls, [("a", "waiting"), ("a", "done"), ("a", None)])

    async def test_a_waiting_tab_that_stops_running_claude_is_uncolored(self):
        await self.painter.update({"a": "waiting"})
        await self.painter.update({})
        self.assertEqual(self.paint.calls, [("a", "waiting"), ("a", None)])

    async def test_a_failed_paint_is_retried_on_the_next_update(self):
        failing = TabPainter(self.fail_once())
        with self.assertRaises(RuntimeError):
            await failing.update({"a": "waiting"})
        await failing.update({"a": "waiting"})
        self.assertEqual(self.paint.calls, [("a", "waiting")])

    def fail_once(self):
        calls = iter([RuntimeError("session closed")])

        async def paint(session_id, on):
            error = next(calls, None)
            if error:
                raise error
            await self.paint(session_id, on)
        return paint


class StatusesOfTest(unittest.TestCase):
    def test_flattens_the_panel_state_to_session_statuses(self):
        state = {"projects": [{"sessions": [{"id": "a", "status": "waiting"}]},
                              {"sessions": [{"id": "b", "status": "idle"}]}]}
        self.assertEqual(statuses_of(state), {"a": "waiting", "b": "idle"})

    def test_pinned_closed_conversations_are_not_iterm_sessions(self):
        state = {"projects": [{"sessions": [{"id": "a", "status": "idle"}, {"id": "c-old", "status": "closed"}]}]}
        self.assertEqual(statuses_of(state), {"a": "idle"})


class ConversationsOfTest(unittest.TestCase):
    def test_maps_each_open_tab_to_its_conversation(self):
        state = {"projects": [{"sessions": [{"id": "a", "status": "idle", "conversation": "c-a"},
                                            {"id": "b", "status": "idle", "conversation": ""},
                                            {"id": "c-old", "status": "closed", "conversation": "c-old"}]}]}
        self.assertEqual(conversations_of(state), {"a": "c-a"})


if __name__ == "__main__":
    unittest.main()
