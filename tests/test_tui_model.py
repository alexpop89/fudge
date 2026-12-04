import unittest

from claude_projects.tui_model import Line, Span, Ui, body_lines, footer_lines, keys_of, layout, move

NOW = 1_800_000_000.0


def live(sid, name, status, **extra):
    row = {"id": sid, "name": name, "status": status, "since": NOW - 120, "agents": [], "pinned": False, "conversation": sid}
    return dict(row, **extra)


def closed(sid, name):
    return {"id": sid, "name": name, "status": "closed", "pinned": True, "updated": NOW - 5 * 86400, "agents": []}


STATE = {"projects": [
    {"key": "/w", "label": "webapp", "path": "~/code/webapp", "sessions": [
        live("a", "fix login redirect", "waiting"),
        live("b", "add rate limiting", "working", pinned=True,
             agents=[{"type": "Explore", "description": "Map the API routes", "started": NOW - 60, "parked": False}]),
        closed("c", "old checkout bug")]},
    {"key": "/d", "label": "docs", "path": "~/code/docs", "sessions": [live("d", "release notes", "done")]}]}
HISTORY = {"conversations": [{"id": "o1", "title": "MR4GBI SQL", "prompt": "sql", "label": "f4gi", "path": "~/f4gi", "updated": NOW - 86400},
                             {"id": "o2", "title": "Paper notes", "prompt": "arxiv", "label": "~", "path": "~", "updated": NOW - 7 * 86400}],
           "total": 2}


def text(line, width=48):
    cells = [" "] * width
    for x, chunk, _ in layout(line, width):
        cells[x:x + len(chunk)] = chunk
    return "".join(cells).rstrip()


def screen(ui=None, width=48):
    return [text(line, width) for line in body_lines(STATE, HISTORY, ui or Ui(), NOW)]


class BodyLinesTest(unittest.TestCase):
    def test_sections_and_rows_in_the_panels_order(self):
        self.assertEqual(screen(), [
            "Needs you                                      1",
            "  ● fix login redirect                webapp  2m",
            "Finished                                       1",
            "  ● release notes                       docs  2m",
            "",
            "▾ webapp ~/code/webapp                         3",
            "  ● fix login redirect                   waiting",
            "⚲ ● add rate limiting                    working",
            "      ↳ Map the API routes           Explore  1m",
            "⚲ ○ old checkout bug                          5d",
            "▾ docs ~/code/docs                             1",
            "  ● release notes                           done",
            "",
            "▸ Older conversations                          2"])

    def test_only_rows_you_can_act_on_are_selectable(self):
        self.assertEqual(keys_of(body_lines(STATE, HISTORY, Ui(), NOW)),
                         ["n:a", "f:d", "p:/w", "s:a", "s:b", "c:c", "p:/d", "s:d", "older"])

    def test_a_collapsed_project_hides_its_sessions(self):
        lines = screen(Ui(collapsed={"/w"}))
        self.assertIn("▸ webapp ~/code/webapp                         3", lines)
        self.assertFalse(any("add rate limiting" in line for line in lines))

    def test_older_conversations_open_and_filter_by_search(self):
        self.assertEqual(screen(Ui(older_open=True))[-2:], ["  ○ MR4GBI SQL                          f4gi  1d",
                                                            "  ○ Paper notes                            ~  7d"])
        searched = screen(Ui(older_open=True, searching=True, query="arx"))
        self.assertEqual(searched[-2:], ["  / arx▏", "  ○ Paper notes                            ~  7d"])

    def test_long_names_are_cut_so_the_status_column_stays_visible(self):
        self.assertEqual(text(body_lines(STATE, HISTORY, Ui(), NOW)[6], width=28), "  ● fix login redi…  waiting")


class SelectionTest(unittest.TestCase):
    def test_moves_between_selectable_rows_and_stops_at_the_ends(self):
        keys = ["n:a", "s:a", "s:b"]
        self.assertEqual([move(keys, "n:a", 1), move(keys, "s:b", 1), move(keys, "n:a", -1)], ["s:a", "s:b", "n:a"])

    def test_a_vanished_selection_falls_back_to_the_first_row(self):
        self.assertEqual(move(["s:a", "s:b"], "s:gone", 0), "s:a")
        self.assertEqual(move([], "s:gone", 1), "")


class FooterLinesTest(unittest.TestCase):
    def test_usage_with_a_bar_the_width_of_the_pane_and_a_warning_when_ahead_of_pace(self):
        usage = {"as_of": NOW - 70, "limits": [{"label": "Week", "percent": 21, "resets_at": NOW + 3 * 86400 + 16 * 3600, "runs_out_at": None},
                                              {"label": "Fable week", "percent": 64, "resets_at": NOW + 86400, "runs_out_at": NOW + 3600}]}
        lines = [text(line, 40) for line in footer_lines(usage, 40, NOW)]
        self.assertEqual(lines[0], "Usage                           as of 1m")
        self.assertEqual(lines[1], "Week       █████░░░░░░░░░░░░░░░░░░░  21%")
        self.assertTrue(lines[2].startswith("resets ") and lines[2].endswith("· in 3d 16h"))
        self.assertTrue(lines[-1].startswith("at this rate, runs out "))

    def test_no_usage_means_no_footer(self):
        self.assertEqual(footer_lines(None, 40, NOW), [])


class LayoutTest(unittest.TestCase):
    def test_right_spans_are_right_aligned_and_styles_kept(self):
        line = Line((Span("left", "bold"),), (Span("right", "muted"),))
        self.assertEqual(layout(line, 20), [(0, "left", "bold"), (15, "right", "muted")])


if __name__ == "__main__":
    unittest.main()
