"""End to end without iTerm2: real registry files, hook store and HTTP server over fake sessions."""
import asyncio
import json
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

from claude_projects.claude_registry import ClaudeRegistry
from claude_projects.seen_store import SeenStore
from claude_projects.history_index import DirectTranscripts
from claude_projects.hook import handle
from claude_projects.iterm_bridge import focus_session
from claude_projects.moves import FollowingRegistry
from claude_projects.panel_address import PanelAddress
from claude_projects.iterm_launcher import ItermLauncher
from claude_projects.iterm_source import ItermSessionSource
from claude_projects.iterm_terminal import ItermTerminal
from claude_projects.projects import ProjectResolver
from claude_projects.resumer import Resumer
from claude_projects.open_conversations import OpenConversations
from claude_projects.server import PanelServer
from claude_projects.session_details import DetailsLookup
from claude_projects.status_store import StatusStore
from claude_projects.view_model import ViewBuilder
from claude_projects.wiring import Services, build_routes
from tests.support import (FakeApp, FakeSession, FakeTab, FakeWindow, FakeTabFactory, claude_session,
                           cli_user, end_notice, http_request, write_transcript)

CLI_ID = "11111111-1111-4111-8111-111111111111"
SDK_ID = "22222222-2222-4222-8222-222222222222"
LIVE_ID = "33333333-3333-4333-8333-333333333333"
LAUNCHER_ID = "44444444-4444-4444-8444-444444444444"
BUILD_ID = "55555555-5555-4555-8555-555555555555"


class FakeClaudeSession(FakeSession):
    """A session whose Claude registry entry the test can change."""

    def __init__(self, session_id, path, pid, registry_dir):
        super().__init__(session_id, processTitle="claude", commandLine="claude", autoName="✳ pawpy sleep fix",
                         path=path, jobPid=pid)
        self.entry_path = registry_dir / f"{pid}.json"
        self.write_entry(pid=pid, cwd=path, status="idle", name="pawpy-3f", nameSource="derived")

    def write_entry(self, **fields):
        entry = json.loads(self.entry_path.read_text()) if self.entry_path.exists() else {}
        self.entry_path.write_text(json.dumps(dict(entry, **fields)))


class PanelEndToEndTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / "sessions").mkdir()
        self.projects = base / "home" / "projects"
        self.workdir = base / "home" / "p" / "pawpy"
        self.workdir.mkdir(parents=True)
        self.store, registry = StatusStore(base / "status"), ClaudeRegistry(base / "sessions", alive=lambda pid: pid != 1)
        self.byte = claude_session("S-BYTE", "Chat", "/Users/me/work/byte")
        self.pawpy = FakeClaudeSession("S-PAWPY", "/Users/me/p/pawpy", 9308, base / "sessions")
        self.app = app = FakeApp(FakeWindow(FakeTab(self.byte), FakeTab(self.pawpy)))
        terminal = ItermTerminal(app)
        resolver = ProjectResolver(git_root=lambda cwd: None)
        shown = FollowingRegistry(registry)  # as app.py wires it
        builder = ViewBuilder(DetailsLookup(self.store, shown, SeenStore(base / "seen")), resolver, home="/Users/me")
        self.write_history()
        opened = OpenConversations(registry, lambda tab_id: app.get_session_by_id(tab_id) is not None)
        self.new_tab = FakeSession("S-NEW")
        self.factory = FakeTabFactory(self.new_tab)
        resumer = Resumer(partial(DirectTranscripts, self.projects), opened, ItermLauncher(self.factory))
        self.server = PanelServer(build_routes(Services(ItermSessionSource(app), builder, terminal, resumer, opened)))
        self.base = await self.server.start()

    def write_history(self):
        cwd = str(self.workdir)
        write_transcript(self.projects, CLI_ID, [cli_user("fix sleep log", cwd=cwd)])
        write_transcript(self.projects, SDK_ID, [cli_user("sdk", cwd=cwd, entrypoint="sdk-cli")])
        write_transcript(self.projects, LIVE_ID, [cli_user("running now", cwd=cwd)])
        (self.tmp_sessions() / "9999.json").write_text(json.dumps({"pid": 9999, "sessionId": LIVE_ID}))

    def tmp_sessions(self):
        return self.projects.parent.parent / "sessions"

    async def asyncTearDown(self):
        await self.server.close()
        self.tmp.cleanup()

    def hook(self, event_name, session_id):
        handle({"hook_event_name": event_name, "cwd": "/Users/me/work/byte"}, {"ITERM_SESSION_ID": f"w0t0p0:{session_id}"}, self.store)

    async def sessions(self):
        status, _, body = await http_request(self.base + "state")
        self.assertEqual(status, 200)
        return {s["id"]: s for p in json.loads(body)["projects"] for s in p["sessions"]}

    async def test_registry_status_with_hook_fallback(self):
        self.hook("UserPromptSubmit", "S-BYTE")
        sessions = await self.sessions()
        self.assertEqual((sessions["S-BYTE"]["status"], sessions["S-PAWPY"]["status"]), ("working", "idle"))
        self.assertEqual(sessions["S-PAWPY"]["name"], "pawpy sleep fix")

    async def test_session_end_returns_hook_only_session_to_unknown(self):
        self.hook("PermissionRequest", "S-BYTE")
        self.assertEqual((await self.sessions())["S-BYTE"]["status"], "waiting")
        self.hook("SessionEnd", "S-BYTE")
        self.assertEqual((await self.sessions())["S-BYTE"]["status"], "unknown")

    async def test_background_subagents_show_under_their_session_until_they_stop(self):
        env = {"ITERM_SESSION_ID": "w0t0p0:S-BYTE"}
        handle({"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "Explore"}, env, self.store)
        task = {"id": "a1", "type": "subagent", "status": "running", "description": "Map hooks", "agent_type": "Explore"}
        handle({"hook_event_name": "Stop", "background_tasks": [task]}, env, self.store)
        agents = (await self.sessions())["S-BYTE"]["agents"]
        self.assertEqual([(a["type"], a["description"]) for a in agents], [("Explore", "Map hooks")])
        handle({"hook_event_name": "SubagentStop", "agent_id": "a1"}, env, self.store)
        self.assertEqual((await self.sessions())["S-BYTE"]["agents"], [])

    async def test_a_headless_build_shows_under_the_session_that_launched_it_until_it_is_gone(self):
        self.pawpy.write_entry(sessionId=LAUNCHER_ID)
        build_registry = self.tmp_sessions() / "9400.json"
        build_registry.write_text(json.dumps({"pid": 9400, "sessionId": BUILD_ID}))
        headless = {"ITERM_SESSION_ID": "w0t0p0:S-PAWPY", "CLAUDE_CODE_SESSION_ATTENDED": "0", "FUDGE_LAUNCHED_BY": LAUNCHER_ID}
        with mock.patch("claude_projects.builds.time") as builds_clock, mock.patch("claude_projects.subagents.time") as agents_clock:
            builds_clock.time.return_value, agents_clock.time.return_value = 100.0, 200.0
            handle({"hook_event_name": "SessionStart", "session_id": BUILD_ID, "cwd": "/Users/me/work/background-work-rows"}, headless, self.store)
            handle({"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "Explore"}, {"ITERM_SESSION_ID": "w0t0p0:S-PAWPY"}, self.store)
        sessions = await self.sessions()
        self.assertEqual([(a["type"], a["description"]) for a in sessions["S-PAWPY"]["agents"]], [("build", "background-work-rows"), ("Explore", "")])
        self.assertEqual(sessions["S-BYTE"]["agents"], [])  # no conversation id to look under
        build_registry.unlink()  # a build that crashed leaves its file, but no live Claude
        self.assertEqual([a["type"] for a in (await self.sessions())["S-PAWPY"]["agents"]], ["Explore"])

    async def test_a_background_shell_shows_under_its_session_until_the_transcript_records_its_end(self):
        self.pawpy.write_entry(sessionId=LAUNCHER_ID)
        prompt = cli_user("run the tests", cwd=str(self.workdir))
        transcript = write_transcript(self.projects, LAUNCHER_ID, [prompt])
        started = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": LAUNCHER_ID, "transcript_path": str(transcript),
                   "tool_input": {"command": "npm test", "description": "Run the tests"}, "tool_response": {"backgroundTaskId": "b1"}}
        handle(started, {"ITERM_SESSION_ID": "w0t0p0:S-PAWPY"}, self.store)
        self.assertEqual([(a["type"], a["description"]) for a in (await self.sessions())["S-PAWPY"]["agents"]], [("shell", "Run the tests")])
        write_transcript(self.projects, LAUNCHER_ID, [prompt, end_notice("b1")])  # no turn ends, so no Stop reaches the hook
        self.assertEqual((await self.sessions())["S-PAWPY"]["agents"], [])

    def move_to_the_background(self, new):
        """The background service runs `new`, and the process in pawpy's tab is parked on it."""
        entry = {"sessionId": new, "cwd": str(self.workdir), "kind": "bg", "jobId": new[:8], "status": "busy"}
        (self.tmp_sessions() / "9500.json").write_text(json.dumps(entry))
        self.pawpy.write_entry(parkedJobId=new[:8])

    async def test_the_tab_a_conversation_was_moved_from_is_the_new_one_to_the_panel_and_to_a_click(self):
        self.pawpy.write_entry(sessionId=CLI_ID)  # the copy left behind, idle
        self.move_to_the_background(BUILD_ID)
        row = (await self.sessions())["S-PAWPY"]
        self.assertEqual((row["conversation"], row["status"]), (BUILD_ID, "working"))
        address = PanelAddress(self.tmp_sessions().parent / "panel-address.json")
        address.save(self.base)
        with mock.patch("claude_projects.iterm_bridge.start_iterm_script") as start:  # never the real one
            self.assertEqual(await asyncio.to_thread(focus_session, BUILD_ID, address, self.tmp_sessions()), "")
        start.assert_not_called()
        self.assertEqual(self.pawpy.activations, [(True, True)])

    async def test_clicking_a_session_activates_it(self):
        status, _, _ = await http_request(self.base + "focus?id=S-BYTE", "POST")
        self.assertEqual((status, self.byte.activations, self.pawpy.activations), (204, [(True, True)], []))

    async def test_resume_types_the_exact_command_into_a_new_tab(self):
        status, _, body = await http_request(self.base + f"resume?id={CLI_ID}", "POST")
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        self.assertEqual(self.factory.calls, 1)
        self.assertEqual(self.new_tab.sent, [(f"cd {self.workdir} && claude --resume {CLI_ID}\r", True)])

    async def test_a_resumed_conversation_cannot_be_resumed_again_until_its_tab_closes(self):
        await http_request(self.base + f"resume?id={CLI_ID}", "POST")
        self.app.windows[0].tabs.append(FakeTab(self.new_tab))
        self.assertEqual((await http_request(self.base + f"resume?id={CLI_ID}", "POST"))[0], 409)
        self.app.windows[0].tabs.pop()
        self.assertEqual((await http_request(self.base + f"resume?id={CLI_ID}", "POST"))[0], 200)

    async def test_resume_of_an_sdk_conversation_is_404(self):
        self.assertEqual((await http_request(self.base + f"resume?id={SDK_ID}", "POST"))[0], 404)
        self.assertEqual(self.new_tab.sent, [])

    async def test_a_conversation_started_after_the_script_can_be_opened(self):
        url = self.base + f"resume?id={BUILD_ID}"
        self.assertEqual((await http_request(url, "POST"))[0], 404)
        write_transcript(self.projects, BUILD_ID, [cli_user("started since", cwd=str(self.workdir))])
        self.assertEqual((await http_request(url, "POST"))[0], 200)

    async def test_resume_of_a_live_conversation_is_409(self):
        status, _, body = await http_request(self.base + f"resume?id={LIVE_ID}", "POST")
        self.assertEqual((status, json.loads(body)["error"]), (409, "That conversation is already open."))
        self.assertEqual(self.new_tab.sent, [])


if __name__ == "__main__":
    unittest.main()
