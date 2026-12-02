import asyncio
import json
import unittest

from claude_projects.server import Asset, PanelServer, Routes
from tests.support import http_request

SID = "38185197-ecb0-41dd-9ec7-1703134e950f"


class PanelServerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.focused, self.renamed, self.resumed, self.state_error, self.pins = [], [], [], None, []
        self.resume_result = {"ok": True}
        assets = {"": Asset("text/html; charset=utf-8", b"<p>page</p>"), "panel.css": Asset("text/css", b"p{}")}
        self.server_routes = Routes(assets, self._state, self._focus, self._rename, self._history, self._resume, self._pin)
        self.server = PanelServer(self.server_routes, token="tok")
        self.base = await self.server.start()

    async def asyncTearDown(self):
        await self.server.close()

    async def _state(self):
        if self.state_error:
            raise self.state_error
        return {"projects": [{"label": "pawpy"}]}

    async def _focus(self, session_id):
        self.focused.append(session_id)
        return session_id == "known"

    async def _rename(self, session_id, name):
        self.renamed.append((session_id, name))
        return {"ok": True, "name": name} if name else {"ok": False, "error": "The name can't be empty."}

    async def _history(self):
        return {"conversations": [{"id": SID}], "total": 1, "limit": 200}

    async def _resume(self, session_id):
        self.resumed.append(session_id)
        return self.resume_result

    async def _pin(self, session_id, pinned):
        self.pins.append((session_id, pinned))

    async def test_pin_and_unpin_a_conversation(self):
        for on, pinned in (("1", True), ("0", False)):
            status, _, _ = await http_request(f"{self.base}pin?id={SID}&on={on}", method="POST")
            self.assertEqual(status, 204)
        self.assertEqual(self.pins, [(SID, True), (SID, False)])

    async def test_pin_rejects_bad_ids_or_switches_without_calling_it(self):
        for query in ("id=../x&on=1", f"id={SID}&on=yes", f"id={SID}"):
            status, _, _ = await http_request(f"{self.base}pin?{query}", method="POST")
            self.assertEqual(status, 400)
        self.assertEqual(self.pins, [])

    async def test_url_is_localhost_with_token(self):
        self.assertRegex(self.base, r"^http://127\.0\.0\.1:\d+/tok/$")

    async def test_starts_on_a_remembered_port_when_it_is_free(self):
        probe = PanelServer(self.server_routes, token="tok")
        port = int((await probe.start()).split(":")[2].split("/")[0])
        await probe.close()
        again = PanelServer(self.server_routes, token="tok")
        self.assertEqual(await again.start(port), f"http://127.0.0.1:{port}/tok/")
        await again.close()

    async def test_falls_back_to_any_free_port_when_the_remembered_one_is_taken(self):
        taken = int(self.base.split(":")[2].split("/")[0])
        other = PanelServer(self.server_routes, token="tok")
        self.assertNotIn(f":{taken}/", await other.start(taken))
        await other.close()

    async def test_serves_page_and_assets(self):
        for path, kind, body in (("", "text/html; charset=utf-8", b"<p>page</p>"), ("panel.css", "text/css", b"p{}")):
            with self.subTest(path=path):
                status, headers, received = await http_request(self.base + path)
                self.assertEqual((status, headers["Content-Type"], received), (200, kind, body))

    async def test_state_is_uncached_json(self):
        status, headers, body = await http_request(self.base + "state")
        self.assertEqual((status, headers["Cache-Control"], json.loads(body)), (200, "no-store", {"projects": [{"label": "pawpy"}]}))

    async def test_focus_known_session(self):
        status, _, _ = await http_request(self.base + "focus?id=known", "POST")
        self.assertEqual((status, self.focused), (204, ["known"]))

    async def test_focus_unknown_session(self):
        self.assertEqual((await http_request(self.base + "focus?id=gone", "POST"))[0], 404)

    async def test_focus_without_id(self):
        self.assertEqual((await http_request(self.base + "focus", "POST"))[0], 400)
        self.assertEqual(self.focused, [])

    async def test_actions_require_post(self):
        for path in ("focus?id=known", "rename?id=s1&name=x", f"resume?id={SID}"):
            with self.subTest(path=path):
                self.assertEqual((await http_request(self.base + path))[0], 404)
        self.assertEqual((self.focused, self.renamed, self.resumed), ([], [], []))

    async def test_rename_decodes_the_name(self):
        status, headers, body = await http_request(self.base + "rename?id=s1&name=pawpy+sleep+%E2%9C%A8", "POST")
        self.assertEqual((status, headers["Content-Type"]), (200, "application/json"))
        self.assertEqual((json.loads(body), self.renamed), ({"ok": True, "name": "pawpy sleep ✨"}, [("s1", "pawpy sleep ✨")]))

    async def test_refused_rename_is_409_with_reason(self):
        status, _, body = await http_request(self.base + "rename?id=s1&name=", "POST")
        self.assertEqual((status, json.loads(body)), (409, {"ok": False, "error": "The name can't be empty."}))

    async def test_rename_without_id(self):
        self.assertEqual((await http_request(self.base + "rename?name=x", "POST"))[0], 400)
        self.assertEqual(self.renamed, [])

    async def test_history_is_uncached_json(self):
        status, headers, body = await http_request(self.base + "history")
        self.assertEqual((status, headers["Cache-Control"], headers["Content-Type"]), (200, "no-store", "application/json"))
        self.assertEqual(json.loads(body)["total"], 1)

    async def test_resume_opens_a_valid_id(self):
        status, headers, body = await http_request(self.base + f"resume?id={SID}", "POST")
        self.assertEqual((status, headers["Content-Type"], json.loads(body), self.resumed), (200, "application/json", {"ok": True}, [SID]))

    async def test_resume_rejects_a_missing_or_malformed_id_without_calling_it(self):
        for query in ("", "?id=", "?id=..%2F", f"?id={SID.upper()}", f"?id={SID}%0A", "?id=S-1", f"?id={SID}/x"):
            with self.subTest(query=query):
                self.assertEqual((await http_request(self.base + "resume" + query, "POST"))[0], 400)
        self.assertEqual(self.resumed, [])

    async def test_resume_of_an_unknown_conversation_is_404(self):
        self.resume_result = None
        self.assertEqual((await http_request(self.base + f"resume?id={SID}", "POST"))[0], 404)

    async def test_a_refused_resume_is_409_with_reason(self):
        self.resume_result = {"ok": False, "error": "That conversation is already open."}
        status, _, body = await http_request(self.base + f"resume?id={SID}", "POST")
        self.assertEqual((status, json.loads(body)), (409, self.resume_result))

    async def test_requests_without_the_token_are_forbidden(self):
        for url in (self.base.replace("/tok/", "/nope/") + "state", self.base.replace("/tok/", "/"), self.base[:-1]):
            with self.subTest(url=url):
                self.assertEqual((await http_request(url))[0], 403)

    async def test_unknown_path(self):
        self.assertEqual((await http_request(self.base + "nope.js"))[0], 404)

    async def test_state_failure_is_500_and_server_keeps_serving(self):
        self.state_error = RuntimeError("iTerm2 went away")
        with self.assertLogs(level="ERROR"):
            self.assertEqual((await http_request(self.base + "state"))[0], 500)
        self.state_error = None
        self.assertEqual((await http_request(self.base + "state"))[0], 200)

    async def test_malformed_request_is_400(self):
        self.assertEqual((await http_request(self.base, raw=b"GARBAGE\r\n\r\n"))[0], 400)

    async def test_client_hanging_up_does_not_break_the_server(self):
        _, writer = await asyncio.open_connection("127.0.0.1", int(self.base.split(":")[2].split("/")[0]))
        writer.close()
        await asyncio.sleep(0.05)
        self.assertEqual((await http_request(self.base + "state"))[0], 200)


if __name__ == "__main__":
    unittest.main()
