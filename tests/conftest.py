import json
from collections.abc import Callable

import httpx2
import pytest

import pieria_mcp.server as srv

TOKEN = "pieria_SECRETTOKEN0123456789"
ENV = {"PIERIA_URL": "http://pieria.test:8000", "PIERIA_TOKEN": TOKEN}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(srv, "POLL_INTERVAL", 0.01)
    monkeypatch.setattr(srv, "POLL_TIMEOUT", 0.08)


def art(id=1, title="The Starry Night", personal=False, artist="Vincent van Gogh"):
    return {
        "id": id,
        "title": title,
        "artist": artist,
        "year": "1889",
        "image_url": f"/artworks/{id}/display.jpg",
        "thumb_url": f"/artworks/{id}/thumbnail",
        "is_personal": personal,
    }


def display(
    id="living_room",
    kind="canvas",
    live=True,
    updated="2026-01-01T10:00:00Z",
    artwork=None,
    playlist="Impressionists",
    playlist_id=3,
    paused=False,
):
    return {
        "id": id,
        "name": id,
        "live": live,
        "last_seen": updated,
        "updated_at": updated,
        "kind": kind,
        "paused": paused,
        "playlist": playlist,
        "playlist_id": playlist_id,
        "mode": "ken-burns" if kind == "canvas" else None,
        "artwork": artwork if artwork is not None else art(),
        "future_field": 1,
    }


class Fake:
    """A tiny in-memory Pieria. Records every request; `on_post` can mutate state."""

    def __init__(self):
        self.displays = [display()]
        self.playlists = [
            {
                "id": 3,
                "name": "Impressionists",
                "artwork_count": 40,
                "display_time": 30,
                "shuffle": True,
                "default_mode": "ken-burns",
                "is_personal": False,
            },
            {
                "id": 4,
                "name": "Family 2025",
                "artwork_count": 9,
                "display_time": 30,
                "shuffle": True,
                "default_mode": "contain-matte",
                "is_personal": True,
            },
        ]
        self.info = {
            "name": "Pieria",
            "version": "1.1.4",
            "api_version": 1,
            "api_features": ["pause", "show", "quiet"],
            "token_scopes": ["read", "control"],
            "brand_new": True,
        }
        self.artworks = {
            1: {
                **art(1),
                "placard": "Painted in Saint-Remy.",
                "medium": "Oil",
                "culture": "Post-Impressionism",
                "creation_date": "1889",
                "tags": [],
                "license": {
                    "id": "CC0-1.0",
                    "requires_attribution": False,
                    "attribution": "Should not show",
                },
            }
        }
        self.search = {"query": "x", "total": 0, "items": []}
        self.errors: dict[tuple[str, str], tuple[int, dict | str]] = {}
        self.posts: list[tuple[str, dict]] = []
        self.requests: list[httpx2.Request] = []
        self.on_post: Callable[[str, dict], None] | None = None
        self.quiet = {"active": True, "mode": "on", "source": "manual", "until": None}

    def err(self, method, path, status, code, message="m"):
        self.errors[(method, path)] = (status, {"error": {"code": code, "message": message}})

    def handle(self, req: httpx2.Request) -> httpx2.Response:
        self.requests.append(req)
        path = req.url.path.removeprefix("/api/v1")
        if (req.method, path) in self.errors:
            status, body = self.errors[(req.method, path)]
            if isinstance(body, str):
                return httpx2.Response(status, text=body)
            return httpx2.Response(status, json=body)
        if req.method == "POST":
            body = json.loads(req.content or b"{}")
            self.posts.append((path, body))
            if path == "/quiet":
                self.quiet = {**self.quiet, "mode": body["mode"], "until": body.get("until")}
                return httpx2.Response(200, json=self.quiet)
            if self.on_post:
                self.on_post(path, body)
            return httpx2.Response(202, json={"status": "queued"})
        if path == "/info":
            return httpx2.Response(200, json=self.info)
        if path == "/displays":
            return httpx2.Response(200, json=self.displays)
        if path.startswith("/displays/"):
            for d in self.displays:
                if d["id"] == path.split("/")[2]:
                    return httpx2.Response(200, json=d)
            return httpx2.Response(404, json={"error": {"code": "not_found", "message": "x"}})
        if path == "/playlists":
            return httpx2.Response(200, json=self.playlists)
        if path.startswith("/artworks/"):
            a = self.artworks.get(int(path.split("/")[2]))
            if a:
                return httpx2.Response(200, json=a)
            return httpx2.Response(404, json={"error": {"code": "not_found", "message": "x"}})
        if path == "/search":
            return httpx2.Response(200, json=self.search)
        if path == "/quiet":
            return httpx2.Response(200, json=self.quiet)
        return httpx2.Response(404, json={"error": {"code": "not_found", "message": "x"}})

    def transport(self):
        return httpx2.MockTransport(self.handle)


@pytest.fixture
def fake():
    return Fake()


@pytest.fixture
def make(fake):
    def _make(env=None, **extra):
        e = dict(ENV if env is None else env)
        e.update(extra)
        return srv.build_server(e, fake.transport())

    return _make


async def call(server, name, **args):
    """Call a tool through the SDK's own dispatch; returns (is_error, text, structured)."""
    from mcp import Client

    async with Client(server) as c:
        r = await c.call_tool(name, args)
    text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    return bool(r.is_error), text, r.structured_content
