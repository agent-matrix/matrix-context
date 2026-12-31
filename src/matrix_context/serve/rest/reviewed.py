"""Isolated local REST profile. No unscoped routes, console or operator methods."""

from __future__ import annotations

import json
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer

from ...lifecycle.reviewed import Lessons, Member


def handle(store: Lessons, member: Member, path: str, body: dict) -> dict:
    if body.get("scope") != member.scope:
        raise PermissionError
    if path == "/v1/remember":
        if set(body) - {"scope", "expert", "content", "source_event", "tags", "supersedes"}:
            raise ValueError("unexpected field")
        source = body.get("source_event")
        if "tags" in body:
            tags = body["tags"]
            if (
                source is not None
                or not isinstance(tags, list)
                or len(tags) != 1
                or not isinstance(tags[0], str)
                or not tags[0].startswith("source:")
            ):
                raise ValueError("one event required")
            source = tags[0][7:]
        if not isinstance(source, str):
            raise TypeError("source event required")
        return {
            "item": store.remember(
                member, source, body["content"], body["expert"], body.get("supersedes")
            )
        }
    if path != "/v1/recall" or set(body) - {"scope", "query", "pin_experts", "max_tokens"}:
        raise ValueError("unsupported request")
    experts = body.get("pin_experts", ["procedural"])
    if not isinstance(experts, list) or any(t not in ("episodic", "procedural") for t in experts):
        raise ValueError("unsupported expert")
    items = store.recall(
        member, body["query"], experts=tuple(experts), max_tokens=body.get("max_tokens", 600)
    )
    return {"items": items, "pack": {"items": items}}


def create_reviewed_app(
    store: Lessons, resolve: Callable[[str], Member | None], *, port: int = 0
) -> HTTPServer:
    """Resolve a credential afresh on every request. Bind loopback only."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_json(self, status, data):
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            if self.path not in ("/v1/remember", "/v1/recall"):
                return self.send_json(404, {"error": "unknown route"})
            try:
                credentials = self.headers.get_all("Authorization", [])
                if len(credentials) != 1 or not credentials[0].startswith("Bearer "):
                    raise PermissionError
                token = credentials[0][7:]
                member = resolve(token) if token.strip() else None
                if not isinstance(member, Member):
                    raise PermissionError
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise TypeError
                result = handle(store, member, self.path, body)
            except PermissionError:
                return self.send_json(403, {"error": "access denied"})
            except (ValueError, KeyError, TypeError):
                return self.send_json(400, {"error": "invalid request"})
            except Exception:  # noqa: BLE001 - conceal host resolver failures at the HTTP boundary
                return self.send_json(503, {"error": "local service unavailable"})
            return self.send_json(201 if self.path == "/v1/remember" else 200, result)

    return HTTPServer(("127.0.0.1", port), Handler)
