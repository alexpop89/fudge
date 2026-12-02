import unittest

from claude_projects.done_tracker import DoneTracker


class DoneTrackerTest(unittest.TestCase):
    def setUp(self):
        self.tracker = DoneTracker()
        self.tracker.update({"a": "working", "b": "idle"}, focused="b")

    def status(self, session_id, status="idle"):
        return self.tracker.status_for(session_id, status)

    def test_finishing_while_you_look_elsewhere_marks_it_done(self):
        self.tracker.update({"a": "idle", "b": "idle"}, focused="b")
        self.assertEqual(self.status("a"), "done")

    def test_finishing_in_front_of_you_does_not(self):
        self.tracker.update({"a": "idle", "b": "idle"}, focused="a")
        self.assertEqual(self.status("a"), "idle")

    def test_finishing_after_waiting_on_you_counts_too(self):
        self.tracker.update({"a": "waiting", "b": "idle"}, focused="b")
        self.tracker.update({"a": "idle", "b": "idle"}, focused=None)
        self.assertEqual(self.status("a"), "done")

    def test_looking_at_it_clears_it(self):
        self.tracker.update({"a": "idle", "b": "idle"}, focused="b")
        self.tracker.update({"a": "done", "b": "idle"}, focused="a")
        self.tracker.update({"a": "idle", "b": "idle"}, focused="b")
        self.assertEqual(self.status("a"), "idle")

    def test_stays_done_across_polls_that_already_report_done(self):
        self.tracker.update({"a": "idle", "b": "idle"}, focused="b")
        self.tracker.update({"a": "done", "b": "idle"}, focused="b")
        self.assertEqual(self.status("a"), "done")

    def test_working_again_or_closing_ends_it(self):
        self.tracker.update({"a": "idle", "b": "idle"}, focused="b")
        self.tracker.update({"a": "working", "b": "idle"}, focused="b")
        self.assertEqual(self.status("a", "working"), "working")
        self.tracker.update({"a": "idle", "b": "idle"}, focused="b")
        self.tracker.update({"b": "idle"}, focused="b")
        self.assertEqual(self.status("a"), "idle")

    def test_sessions_already_idle_when_the_panel_starts_are_not_marked(self):
        self.tracker.update({"a": "working", "b": "idle"}, focused=None)
        self.assertEqual(self.status("b"), "idle")

    def test_only_idle_is_ever_reported_as_done(self):
        self.tracker.update({"a": "idle", "b": "idle"}, focused="b")
        self.assertEqual(self.status("a", "waiting"), "waiting")


if __name__ == "__main__":
    unittest.main()
