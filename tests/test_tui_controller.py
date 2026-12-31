import unittest

from claude_projects.tui_controller import Controller


def session(sid, status, **extra):
    return dict({"id": sid, "name": f"{sid} chat", "status": status, "since": 100.0, "agents": [], "pinned": False,
                 "conversation": f"conv-{sid}"}, **extra)


class FakeCore:
    def __init__(self):
        self.seen, self.pins, self.notify_ok = [], [], True
        self.projects = [{"key": "/w", "label": "webapp", "path": "~/w", "sessions": [
            session("a", "done"), session("b", "working", pinned=True),
            {"id": "old", "name": "old bug", "status": "closed", "pinned": True, "updated": 1.0, "agents": []}]}]
        self.older = [{"id": "o1", "title": "Paper notes", "prompt": "arxiv", "label": "~", "path": "~", "updated": 1.0},
                      {"id": "o2", "title": "SQL fix", "prompt": "sql", "label": "f4gi", "path": "~/f4gi", "updated": 1.0}]

    def state(self):
        return {"projects": self.projects, "usage": None}

    def history(self):
        return {"conversations": self.older, "total": len(self.older)}

    def mark_seen(self, conversation_id):
        self.seen.append(conversation_id)

    def pin(self, conversation_id, pinned):
        self.pins.append((conversation_id, pinned))

    def resume_command(self, conversation_id):
        return (f"claude --resume {conversation_id}", "") if conversation_id != "o2" else ("", "That conversation is already open.")

    def should_notify(self, session_id, iterm_script_running):
        return self.notify_ok


class FakeEffects:
    def __init__(self):
        self.copied, self.notified, self.focused, self.opened = [], [], [], []
        self.focus_problem, self.open_answer = "The Fudge iTerm2 script isn't running.", None

    def focus(self, conversation):
        self.focused.append(conversation)
        return self.focus_problem

    def open(self, conversation):
        self.opened.append(conversation)
        return self.open_answer

    def copy(self, text):
        self.copied.append(text)
        return True

    def notify(self, message):
        self.notified.append(message)

    def iterm_script_running(self):
        return False


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.core, self.effects = FakeCore(), FakeEffects()
        self.app = Controller(self.core, self.effects, clock=lambda: self.now[0])
        self.app.tick()

    def keys(self, *names):
        for name in names:
            self.app.key(name)

    def test_starts_on_the_first_row_and_arrows_move_the_selection(self):
        self.assertEqual(self.app.ui.selected, "f:a")
        self.keys("down", "down")
        self.assertEqual(self.app.ui.selected, "s:a")

    def test_enter_on_a_project_collapses_it(self):
        self.app.key("click:p:/w")
        self.app.key("enter")
        self.assertEqual(self.app.ui.collapsed, {"/w"})

    def test_enter_on_a_finished_session_marks_it_seen(self):
        self.app.key("enter")
        self.assertEqual(self.core.seen, ["conv-a"])
        self.assertEqual(self.app.message, "Marked as seen.")

    def test_enter_on_a_session_switches_to_its_iterm_tab_or_says_why_not(self):
        self.effects.focus_problem = ""
        self.keys("click:s:b", "enter")
        self.assertEqual((self.effects.focused, self.app.message), (["conv-b"], ""))
        self.effects.focus_problem = "That session is no longer open."
        self.keys("enter")
        self.assertEqual(self.app.message, "That session is no longer open.")

    def test_a_background_conversation_with_no_iterm_script_gets_its_command_copied(self):
        self.effects.focus_problem = None
        self.keys("click:s:b", "enter")
        self.assertEqual(self.effects.copied, ["claude --resume conv-b"])  # whatever the core says reopens it
        self.assertEqual(self.effects.opened, [])  # `focus` tried already: opening would start the script and ask again

    def test_enter_on_a_closed_conversation_opens_it_in_a_new_iterm_tab_when_the_script_runs(self):
        self.effects.open_answer = ""
        self.app.key("double:c:old")
        self.assertEqual((self.effects.opened, self.effects.copied, self.app.message), (["old"], [], "Opened in a new iTerm2 tab."))

    def test_enter_on_a_closed_conversation_copies_its_resume_command(self):
        self.app.key("double:c:old")
        self.assertEqual(self.effects.copied, ["claude --resume old"])
        self.assertIn("claude --resume old", self.app.message)

    def test_a_conversation_that_cannot_be_resumed_says_why(self):
        self.keys("search", "char:s", "char:q", "char:l", "enter")
        self.app.key("click:o:o2")
        self.app.key("enter")
        self.assertEqual((self.effects.copied, self.app.message), ([], "That conversation is already open."))

    def test_p_pins_open_and_older_rows_and_unpins_pinned_ones(self):
        for key in ("click:s:a", "click:s:b", "click:c:old"):
            self.app.key(key)
            self.app.key("pin")
        self.app.key("older")
        self.app.key("click:o:o1")
        self.app.key("pin")
        self.assertEqual(self.core.pins, [("conv-a", True), ("conv-b", False), ("old", False), ("o1", True)])

    def test_slash_searches_older_conversations(self):
        self.keys("search", "char:a", "char:r", "char:x")
        titles = [line.left[-1].text for line in self.app.body() if line.key.startswith("o:")]
        self.assertEqual((self.app.ui.query, titles), ("arx", ["Paper notes"]))
        self.keys("backspace", "escape")
        self.assertEqual((self.app.ui.query, self.app.ui.searching), ("ar", False))

    def test_q_quits_but_not_while_typing_a_search(self):
        self.keys("search", "char:q")
        self.assertTrue(self.app.running)
        self.keys("escape", "char:q")
        self.assertFalse(self.app.running)

    def test_notifies_when_a_session_starts_waiting_unless_the_iterm_script_has_it(self):
        self.core.projects[0]["sessions"][1] = session("b", "waiting")
        self.now[0] += 2
        self.app.tick()
        self.assertEqual(self.effects.notified, ["Claude needs you: b chat (webapp)"])
        self.core.notify_ok = False
        self.core.projects[0]["sessions"][0] = session("a", "waiting")
        self.now[0] += 2
        self.app.tick()
        self.assertEqual(len(self.effects.notified), 1)

    def test_messages_fade_after_a_few_seconds(self):
        self.app.key("enter")
        self.now[0] += 7
        self.app.tick()
        self.assertEqual(self.app.message, "")


if __name__ == "__main__":
    unittest.main()
