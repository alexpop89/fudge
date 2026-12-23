import unittest

from claude_projects.history_view import LIMIT, HistoryView
from claude_projects.labels import CwdLabeller, ProjectLabels
from claude_projects.transcripts import Conversation
from tests.support import FakeRegistry

HOME = "/Users/me"


class FakeIndex:
    def __init__(self, entries):
        self.entries_ = entries

    def entries(self):
        return list(self.entries_)


class MapResolver:
    def root_for(self, cwd):
        return {f"{HOME}/p/pawpy/src": f"{HOME}/p/pawpy"}.get(cwd, cwd)


def convo(session_id, cwd=f"{HOME}/p/pawpy", title="t", prompt="p"):
    return Conversation(session_id, cwd, title, prompt)


def view(entries, live=()):
    labeller = CwdLabeller(MapResolver(), ProjectLabels(HOME))
    return HistoryView(FakeIndex(entries), FakeRegistry(live=live), labeller).build()


class HistoryViewTest(unittest.TestCase):
    def test_payload_shape_matches_the_contract(self):
        payload = view([(convo("a", f"{HOME}/p/pawpy/src", "pawpy sleep fix", "the prompt"), 1755803561.9)])
        self.assertEqual(payload, {"conversations": [{
            "id": "a", "title": "pawpy sleep fix", "prompt": "the prompt", "label": "pawpy",
            "path": "~/p/pawpy", "updated": 1755803561}], "total": 1, "limit": LIMIT})

    def test_newest_first(self):
        payload = view([(convo("old"), 100.0), (convo("new"), 300.0), (convo("mid"), 200.0)])
        self.assertEqual([row["id"] for row in payload["conversations"]], ["new", "mid", "old"])

    def test_live_conversations_are_excluded_from_rows_and_total(self):
        payload = view([(convo("a"), 1.0), (convo("b"), 2.0)], live={"a"})
        self.assertEqual(([row["id"] for row in payload["conversations"]], payload["total"]), (["b"], 1))

    def test_the_copy_a_move_left_behind_is_left_out_while_what_it_went_on_as_is_open(self):
        old = Conversation("old", f"{HOME}/p/pawpy", "t", "p", continued_in="new")
        entries = [(old, 1.0), (convo("new"), 2.0)]
        self.assertEqual(view(entries, live={"new"})["total"], 0)
        self.assertEqual([row["id"] for row in view(entries)["conversations"]], ["new", "old"])

    def test_capped_at_the_limit_but_total_is_the_full_count(self):
        entries = [(convo(f"c{n}"), float(n)) for n in range(LIMIT + 5)]
        payload = view(entries)
        self.assertEqual((len(payload["conversations"]), payload["total"]), (LIMIT, LIMIT + 5))
        self.assertEqual(payload["conversations"][0]["id"], f"c{LIMIT + 4}")

    def test_the_home_folder_is_tilde(self):
        row = view([(convo("a", HOME), 1.0)])["conversations"][0]
        self.assertEqual((row["label"], row["path"]), ("~", "~"))

    def test_empty(self):
        self.assertEqual(view([]), {"conversations": [], "total": 0, "limit": LIMIT})

    def test_limit_is_200(self):
        self.assertEqual(LIMIT, 200)


if __name__ == "__main__":
    unittest.main()
