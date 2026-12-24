import asyncio
import json
import unittest

from claude_projects.server import PanelServer, Routes
from tests.support import SID, http_request


class PanelServerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.focused, self.resumed, self.state_error = [], [], None
        self.resume_result = {"ok": True}
        self.server_routes = Routes(self._state, self._focus, self._resume)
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

    async def _resume(self, session_id):
        self.resumed.append(session_id)
        return self.resume_result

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
        for path in ("focus?id=known", f"resume?id={SID}"):
            with self.subTest(path=path):
                self.assertEqual((await http_request(self.base + path))[0], 404)
        self.assertEqual((self.focused, self.resumed), ([], []))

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

    async def test_unknown_path_and_what_the_old_page_asked_for_are_404(self):
        """An old page left open in iTerm2's toolbelt asks for these, and is done once it is told no."""
        for method, path in (("GET", "nope.js"), ("GET", ""), ("GET", "history"), ("POST", "rename?id=s1&name=x"),
                             ("POST", f"pin?id={SID}&on=1")):
            with self.subTest(method=method, path=path):
                self.assertEqual((await http_request(self.base + path, method))[0], 404)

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
