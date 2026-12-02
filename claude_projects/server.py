"""A tiny localhost HTTP server for the toolbelt web view (stdlib only)."""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
from dataclasses import dataclass
from typing import Awaitable, Callable, Dict, Optional, Tuple
from urllib.parse import SplitResult, parse_qs, urlsplit

from .transcripts import is_session_id

Response = Tuple[int, str, bytes]
_TEXT = "text/plain; charset=utf-8"
_JSON = "application/json"
_REASONS = {200: "OK", 204: "No Content", 400: "Bad Request", 403: "Forbidden", 404: "Not Found",
            409: "Conflict", 500: "Internal Server Error"}
_MAX_HEADER_LINES = 100


@dataclass(frozen=True)
class Asset:
    content_type: str
    body: bytes


@dataclass(frozen=True)
class Routes:
    assets: Dict[str, Asset]  # keyed by path below the token; "" is the page itself
    state: Callable[[], Awaitable[dict]]
    focus: Callable[[str], Awaitable[bool]]
    rename: Callable[[str, str], Awaitable[dict]]  # returns {"ok": True, "name"} or {"ok": False, "error"}
    history: Callable[[], Awaitable[dict]]
    resume: Callable[[str], Awaitable[Optional[dict]]]  # None: unknown; else {"ok": True} or {"ok": False, "error"}
    pin: Callable[[str, bool], Awaitable[None]]  # pin(conversation_id, pinned)


class PanelServer:
    """Serves everything under a random path token, so only the web view we register can use it."""

    def __init__(self, routes: Routes, token: str = ""):
        self._routes, self._token = routes, token or secrets.token_urlsafe(18)
        self._server = None

    async def start(self, port: int = 0) -> str:
        try:
            self._server = await asyncio.start_server(self._handle, "127.0.0.1", port)
        except OSError:  # the remembered port is taken; any free port will do
            self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        bound_port = self._server.sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{bound_port}/{self._token}/"

    async def serve_forever(self) -> None:
        await self._server.serve_forever()

    async def close(self) -> None:
        self._server.close()
        await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            writer.write(_encode(*await self._respond(reader)))
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()

    async def _respond(self, reader: asyncio.StreamReader) -> Response:
        try:
            method, target = await _read_request(reader)
        except ValueError:
            return 400, _TEXT, b"bad request"
        return await self._safe_dispatch(method, urlsplit(target))

    async def _safe_dispatch(self, method: str, url: SplitResult) -> Response:
        try:
            return await self._dispatch(method, url)
        except Exception:  # noqa: BLE001 - report the failure, keep serving
            logging.exception("Fudge request failed: %s %s", method, url.path)
            return 500, _TEXT, b"internal error"

    async def _dispatch(self, method: str, url: SplitResult) -> Response:
        prefix = f"/{self._token}/"
        if not url.path.startswith(prefix):
            return 403, _TEXT, b"forbidden"
        path, query = url.path[len(prefix):], parse_qs(url.query)
        if method == "GET" and path in self._routes.assets:
            return _asset(self._routes.assets[path])
        handlers = {("GET", "state"): self._state, ("GET", "history"): self._history, ("POST", "focus"): self._focus,
                    ("POST", "rename"): self._rename, ("POST", "resume"): self._resume, ("POST", "pin"): self._pin}
        handler = handlers.get((method, path))
        return await handler(query) if handler else (404, _TEXT, b"not found")

    async def _state(self, _query: dict) -> Response:
        return 200, _JSON, json.dumps(await self._routes.state()).encode("utf-8")

    async def _history(self, _query: dict) -> Response:
        return 200, _JSON, json.dumps(await self._routes.history()).encode("utf-8")

    async def _resume(self, query: dict) -> Response:
        session_id = _param(query, "id")
        if not is_session_id(session_id):
            return 400, _TEXT, b"bad id"
        result = await self._routes.resume(session_id)
        if result is None:
            return 404, _TEXT, b"no such conversation"
        return (200 if result.get("ok") else 409), _JSON, json.dumps(result).encode("utf-8")

    async def _pin(self, query: dict) -> Response:
        session_id, switch = _param(query, "id"), _param(query, "on")
        if not is_session_id(session_id) or switch not in ("0", "1"):
            return 400, _TEXT, b"bad id or switch"
        await self._routes.pin(session_id, switch == "1")
        return 204, _TEXT, b""

    async def _focus(self, query: dict) -> Response:
        session_id = _param(query, "id")
        if not session_id:
            return 400, _TEXT, b"missing id"
        found = await self._routes.focus(session_id)
        return (204, _TEXT, b"") if found else (404, _TEXT, b"no such session")

    async def _rename(self, query: dict) -> Response:
        session_id = _param(query, "id")
        if not session_id:
            return 400, _TEXT, b"missing id"
        result = await self._routes.rename(session_id, _param(query, "name"))
        return (200 if result.get("ok") else 409), _JSON, json.dumps(result).encode("utf-8")


def _param(query: dict, name: str) -> str:
    return query.get(name, [""])[0]


def _asset(asset: Asset) -> Response:
    return 200, asset.content_type, asset.body


async def _read_request(reader: asyncio.StreamReader) -> Tuple[str, str]:
    parts = (await reader.readline()).decode("latin-1").split()
    if len(parts) != 3:
        raise ValueError("malformed request line")
    await _skip_headers(reader)
    return parts[0], parts[1]


async def _skip_headers(reader: asyncio.StreamReader) -> None:
    for _ in range(_MAX_HEADER_LINES):
        if await reader.readline() in (b"\r\n", b"\n", b""):
            return
    raise ValueError("too many headers")


def _encode(status: int, content_type: str, body: bytes) -> bytes:
    head = (f"HTTP/1.1 {status} {_REASONS.get(status, 'Unknown')}\r\nContent-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
    return head.encode("latin-1") + body
