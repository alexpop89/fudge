import unittest

from claude_projects.auto_namer import DELAY_SECONDS, AutoNamer
from claude_projects.iterm_terminal import ItermTerminal
from claude_projects.view_model import SessionSnapshot
from tests.support import IDLE_SCREEN, FakeApp, FakeRegistry, FakeSession, FakeTab, FakeWindow

CLAUDE_ID = "38185197-ecb0-41dd-9ec7-1703134e950f"
STARTED_MS = 1_700_000_000_000
DUE = STARTED_MS / 1000 + DELAY_SECONDS
UNNAMED = {"sessionId": CLAUDE_ID, "startedAt": STARTED_MS, "status": "idle", "statusUpdatedAt": STARTED_MS + 60_000,
           "name": "pawpy-3f", "nameSource": "derived"}


class FakeSuggest:
    """Stands in for ConversationNamer: the name to type, or None to leave the conversation alone."""

    def __init__(self, name="Herdr-style iTerm panel"):
        self.name, self.lookups = name, 0

    def __call__(self, session_id):
        self.lookups += 1
        return self.name


class AutoNamerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = FakeSession("S1")
        self.session.screen = list(IDLE_SCREEN)
        self.registry = FakeRegistry({42: dict(UNNAMED)})
        self.suggest = FakeSuggest()
        self.namer = AutoNamer(self.registry, ItermTerminal(FakeApp(FakeWindow(FakeTab(self.session)))), self.suggest)

    async def tick(self, now=DUE):
        await self.namer.tick([SessionSnapshot("S1", "Chat", "/p", pid=42)], now)

    def entry(self, **fields):
        self.registry.entries[42] = dict(UNNAMED, **fields)

    async def test_renames_an_unnamed_conversation_five_minutes_after_it_started(self):
        await self.tick()
        self.assertEqual(self.session.sent, [("/rename Herdr-style iTerm panel\r", True)])

    async def test_only_once_per_conversation(self):
        await self.tick()
        await self.tick(DUE + 60)
        self.assertEqual(len(self.session.sent), 1)

    async def test_waits_out_the_first_five_minutes(self):
        await self.tick(DUE - 1)
        self.assertEqual(self.session.sent, [])

    async def test_never_touches_a_name_the_user_gave(self):
        self.entry(nameSource="user")
        await self.tick()
        self.assertEqual(self.session.sent, [])

    async def test_leaves_alone_what_the_namer_declines_and_asks_only_once(self):
        self.suggest.name = None  # named before a resume, or nothing to name it after
        await self.tick()
        await self.tick(DUE + 60)
        self.assertEqual((self.session.sent, self.suggest.lookups), ([], 1))

    async def test_skips_conversations_where_no_turn_has_run(self):
        self.entry(statusUpdatedAt=STARTED_MS + 500)
        await self.tick()
        self.assertEqual((self.session.sent, self.suggest.lookups), ([], 0))

    async def test_waits_while_claude_is_busy_or_the_input_box_has_text(self):
        self.entry(status="busy")
        await self.tick()
        self.entry()
        self.session.screen = IDLE_SCREEN[:4] + ["❯ half-written prompt"] + IDLE_SCREEN[5:]
        await self.tick()
        self.assertEqual(self.session.sent, [])
        self.session.screen = list(IDLE_SCREEN)
        await self.tick()
        self.assertEqual(self.session.sent, [("/rename Herdr-style iTerm panel\r", True)])
        self.assertEqual(self.suggest.lookups, 1)

    async def test_sessions_without_a_registry_entry_are_ignored(self):
        self.registry.entries.clear()
        await self.tick()
        self.assertEqual((self.session.sent, self.suggest.lookups), ([], 0))


if __name__ == "__main__":
    unittest.main()
