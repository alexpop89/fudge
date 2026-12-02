import unittest

from claude_projects.session_details import Details
from claude_projects.view_model import SessionSnapshot, ViewBuilder

HOME = "/Users/me"
AGENTS = ({"id": "a1", "type": "Explore", "description": "", "started": 1700000001.0},)


class FakeDetails:
    """Maps session id to (status, project_dir); the name comes from the snapshot."""

    def __init__(self, by_id):
        self.by_id = by_id

    def details_for(self, snapshot):
        status, project_dir = self.by_id.get(snapshot.session_id, ("unknown", ""))
        return Details(snapshot.name, status, project_dir or snapshot.cwd, 1700000000.0, AGENTS, f"c-{snapshot.session_id}")


class MapResolver:
    def __init__(self, roots):
        self.roots = roots

    def root_for(self, cwd):
        return self.roots.get(cwd, cwd)


class FakePinned:
    """pinned: conversation ids. closed: (root, row) pairs to add. Records which conversations were open."""

    def __init__(self, pinned=(), closed=()):
        self.pinned, self.closed_rows, self.live = set(pinned), list(closed), None

    def is_pinned(self, conversation_id):
        return conversation_id in self.pinned

    def closed(self, live):
        self.live = set(live)
        return list(self.closed_rows)


def build(snapshots, details=None, roots=None, pinned=None):
    builder = ViewBuilder(FakeDetails(details or {}), MapResolver(roots or {}), pinned or FakePinned(), home=HOME)
    return builder.build(snapshots)


def closed_row(conversation_id, order=10_000):
    return {"id": conversation_id, "conversation": conversation_id, "name": "Pinned chat", "status": "closed",
            "pinned": True, "updated": 1, "since": None, "shortcut": "", "order": order, "agents": []}


def snap(session_id, cwd, name=None, shortcut=""):
    return SessionSnapshot(session_id, name or session_id, cwd, shortcut)


class ViewBuilderTest(unittest.TestCase):
    def test_groups_sessions_by_resolved_project(self):
        snapshots = [snap("a", f"{HOME}/work/byte"), snap("b", f"{HOME}/p/pawpy/src"), snap("c", f"{HOME}/work/byte")]
        projects = build(snapshots, roots={f"{HOME}/p/pawpy/src": f"{HOME}/p/pawpy"})["projects"]
        summary = [(p["key"], p["label"], p["path"], [s["id"] for s in p["sessions"]]) for p in projects]
        self.assertEqual(summary, [(f"{HOME}/work/byte", "byte", "~/work/byte", ["a", "c"]),
                                   (f"{HOME}/p/pawpy", "pawpy", "~/p/pawpy", ["b"])])

    def test_row_carries_display_fields(self):
        view = build([snap("a", "/r", name="wiz fix", shortcut="⌘3")], details={"a": ("working", "")})
        self.assertEqual(view["projects"][0]["sessions"], [{
            "id": "a", "name": "wiz fix", "shortcut": "⌘3", "order": 0, "status": "working", "since": 1700000000.0,
            "conversation": "c-a", "pinned": False,
            "agents": [{"id": "a1", "type": "Explore", "description": "", "started": 1700000001.0}]}])

    def test_sessions_sort_by_urgency_then_tab_order(self):
        statuses = {"i1": "idle", "w1": "working", "u1": "unknown", "q1": "waiting", "w2": "working", "d1": "done"}
        view = build([snap(sid, "/r") for sid in statuses], details={sid: (s, "") for sid, s in statuses.items()})
        self.assertEqual([s["id"] for s in view["projects"][0]["sessions"]], ["q1", "d1", "w1", "w2", "i1", "u1"])

    def test_open_sessions_say_whether_their_conversation_is_pinned(self):
        view = build([snap("a", "/r"), snap("b", "/r")], pinned=FakePinned(pinned={"c-b"}))
        self.assertEqual({s["id"]: s["pinned"] for s in view["projects"][0]["sessions"]}, {"a": False, "b": True})

    def test_closed_pinned_conversations_follow_the_open_sessions_of_their_project(self):
        pinned = FakePinned(closed=[("/r", closed_row("c-old"))])
        view = build([snap("a", "/r")], details={"a": ("idle", "")}, pinned=pinned)
        self.assertEqual([s["id"] for s in view["projects"][0]["sessions"]], ["a", "c-old"])
        self.assertEqual(pinned.live, {"c-a"})

    def test_a_project_with_only_pinned_conversations_still_shows(self):
        view = build([], pinned=FakePinned(closed=[(f"{HOME}/p/pawpy", closed_row("c-old"))]))
        self.assertEqual([(p["label"], len(p["sessions"])) for p in view["projects"]], [("pawpy", 1)])

    def test_groups_by_details_project_dir_not_terminal_cwd(self):
        view = build([snap("a", "/somewhere/else")], details={"a": ("idle", "/r/pawpy")})
        self.assertEqual(view["projects"][0]["label"], "pawpy")

    def test_projects_sort_alphabetically_with_home_last(self):
        snapshots = [snap("h", HOME), snap("z", "/x/Zeta"), snap("a", "/x/alpha")]
        self.assertEqual([p["label"] for p in build(snapshots)["projects"]], ["alpha", "Zeta", "~"])

    def test_home_project_is_tilde(self):
        project = build([snap("h", HOME + "/")])["projects"][0]
        self.assertEqual((project["label"], project["path"]), ("~", "~"))

    def test_unknown_directory(self):
        project = build([snap("a", "")])["projects"][0]
        self.assertEqual((project["label"], project["path"]), ("unknown directory", ""))

    def test_similar_prefix_is_not_abbreviated(self):
        self.assertEqual(build([snap("a", "/Users/meadow/x")])["projects"][0]["path"], "/Users/meadow/x")

    def test_no_sessions(self):
        self.assertEqual(build([]), {"projects": []})


if __name__ == "__main__":
    unittest.main()
