import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from claude_projects.status_store import StatusStore
from claude_projects.tab_layout import TabLayout, active_of, places_of, tabs_of


def app(*windows):
    return NS(windows=[NS(tabs=[NS(tab_id=tab_id, sessions=[NS(session_id=s) for s in sessions])
                                for tab_id, sessions in tabs]) for tabs in windows])


class TabsOfTest(unittest.TestCase):
    def test_maps_every_split_of_every_window_to_its_tab(self):
        layout = tabs_of(app([("33", ["A", "B"]), ("37", ["C"])], [("5", ["D"])]))
        self.assertEqual(layout, {"A": "33", "B": "33", "C": "37", "D": "5"})


def split(session_id, x, y, width, height):
    return NS(session_id=session_id, frame=NS(origin=NS(x=x, y=y), size=NS(width=width, height=height)))


class PlacesOfTest(unittest.TestCase):
    def test_gives_the_edges_of_each_split_and_skips_one_not_laid_out(self):
        tab = NS(tab_id="33", sessions=[split("A", 0, 0, 400, 600), split("B", 400, 0, 300, 600), NS(session_id="C", frame=None)])
        self.assertEqual(places_of(NS(windows=[NS(tabs=[tab])])), {"A": {"left": 0, "top": 0, "right": 400, "bottom": 600},
                                                                  "B": {"left": 400, "top": 0, "right": 700, "bottom": 600}})

    def test_names_the_active_split_of_each_tab(self):
        tabs = [NS(tab_id="33", current_session=NS(session_id="B")), NS(tab_id="37", current_session=None)]
        self.assertEqual(active_of(NS(windows=[NS(tabs=tabs)])), {"33": "B"})


class TabLayoutTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.layout = TabLayout(StatusStore(self.dir))

    def written(self):
        return json.loads((self.dir / "layout.json").read_text())["tabs"]

    def test_writes_the_map_where_the_plugin_reads_it(self):
        self.layout.save({"A": "33"})
        self.assertEqual(self.written(), {"A": "33"})

    def test_writes_where_each_split_sits_and_which_is_active(self):
        self.layout.save({"A": "33"}, {"A": {"left": 0, "top": 0, "right": 400, "bottom": 600}}, {"33": "A"})
        written = json.loads((self.dir / "layout.json").read_text())
        self.assertEqual((written["places"]["A"]["right"], written["active"]), (400, {"33": "A"}))

    def test_rewrites_only_when_a_session_moved(self):
        self.layout.save({"A": "33"})
        (self.dir / "layout.json").write_text('{"tabs": {}}')
        self.layout.save({"A": "33"})
        self.assertEqual(self.written(), {})
        self.layout.save({"A": "37"})
        self.assertEqual(self.written(), {"A": "37"})


if __name__ == "__main__":
    unittest.main()
