import logging

import pytest

import pieria_mcp.server as srv
from tests.conftest import ENV, TOKEN, art, call, display

pytestmark = pytest.mark.anyio


# ---- missing configuration -------------------------------------------------------------------


async def test_unconfigured_server_still_answers(fake):
    server = srv.build_server({}, fake.transport())
    err, text, _ = await call(server, "list_displays")
    assert err and "PIERIA_URL" in text and "PIERIA_TOKEN" in text
    assert "Admin -> Settings -> API & Integrations" in text and "control" in text
    assert fake.requests == []


async def test_missing_token_only(fake):
    server = srv.build_server({"PIERIA_URL": "http://x:1"}, fake.transport())
    err, text, _ = await call(server, "now_playing")
    assert err and "PIERIA_TOKEN" in text and "PIERIA_URL is not set" not in text


async def test_url_forms_reach_the_api(fake):
    for url in ("http://pieria.test:8000/", "http://pieria.test:8000/api/v1"):
        fake.requests.clear()
        server = srv.build_server({**ENV, "PIERIA_URL": url}, fake.transport())
        err, _, _ = await call(server, "list_displays")
        assert not err
        assert {str(r.url) for r in fake.requests} >= {"http://pieria.test:8000/api/v1/displays"}


async def test_bearer_sent_and_never_in_output(fake, make):
    server = make()
    err, text, structured = await call(server, "list_displays")
    assert not err
    assert fake.requests[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in text and TOKEN not in str(structured)


# ---- display resolution ----------------------------------------------------------------------


async def test_single_display_default(fake, make):
    err, _, s = await call(make(), "now_playing")
    assert not err and s["display"]["id"] == "living_room"
    assert s["placard"] == "Painted in Saint-Remy." and s["medium"] == "Oil"
    assert s["credit"] is None  # licence does not require it


async def test_env_default_beats_single_live(fake, make):
    fake.displays = [display("a"), display("b", live=False)]
    _, _, s = await call(make(PIERIA_DISPLAY="B"), "now_playing")
    assert s["display"]["id"] == "b"


async def test_only_live_chosen(fake, make):
    fake.displays = [display("a", live=False, kind="eink"), display("b")]
    _, _, s = await call(make(), "now_playing")
    assert s["display"]["id"] == "b"


async def test_ambiguous_lists_choices(fake, make):
    fake.displays = [display("a"), display("b")]
    err, text, _ = await call(make(), "now_playing")
    assert err and "a (canvas, live)" in text and "b (canvas, live)" in text


async def test_explicit_case_insensitive_and_unknown(fake, make):
    fake.displays = [display("Hall"), display("b")]
    _, _, s = await call(make(), "now_playing", display="hALL")
    assert s["display"]["id"] == "Hall"
    err, text, _ = await call(make(), "now_playing", display="nope")
    assert err and "Hall" in text and "No display 'nope'" in text


async def test_no_displays(fake, make):
    fake.displays = []
    err, text, _ = await call(make(), "now_playing")
    assert err and "no displays" in text


async def test_credit_only_when_required(fake, make):
    fake.artworks[1]["license"] = {"requires_attribution": True, "attribution": "Photo: A. Person"}
    _, _, s = await call(make(), "now_playing")
    assert s["credit"] == "Photo: A. Person"


# ---- commands, polling, no double send -------------------------------------------------------


async def test_skip_confirmed_after_update(fake, make):
    def on_post(path, body):
        fake.displays[0] = display(
            updated="2026-01-01T10:00:05Z", artwork=art(2, "Water Lilies", artist="Claude Monet")
        )

    fake.on_post = on_post
    err, _, s = await call(make(), "skip_artwork")
    assert not err and s["status"] == "confirmed"
    assert "Water Lilies" in s["message"]
    assert fake.posts == [("/displays/living_room/commands", {"action": "next"})]


async def test_previous_direction_and_bad_direction(fake, make):
    await call(make(), "skip_artwork", direction="previous")
    assert fake.posts[0][1] == {"action": "previous"}
    err, _, _ = await call(make(), "skip_artwork", direction="sideways")
    assert err


async def test_unconfirmed_is_not_resent(fake, make):
    err, _, s = await call(make(), "skip_artwork")
    assert not err and s["status"] == "accepted_unconfirmed"
    assert "not reported a change" in s["message"]
    assert len(fake.posts) == 1  # exactly one POST, polling is GET only
    polls = [r for r in fake.requests if r.url.path.endswith("/displays/living_room")]
    assert len(polls) >= 2


async def test_eink_applies_at_next_refresh_no_polling(fake, make):
    fake.displays = [display("panel", kind="eink", live=False)]
    err, _, s = await call(make(), "show_artwork", artwork_id=5)
    assert not err and s["status"] == "applies_at_next_refresh"
    assert "next refresh" in s["message"]
    assert not [r for r in fake.requests if r.url.path.endswith("/displays/panel")]


async def test_pause_noop_when_already(fake, make):
    fake.displays = [display(paused=True)]
    _, _, s = await call(make(), "set_paused", paused=True)
    assert s["status"] == "confirmed" and "already paused" in s["message"]
    assert fake.posts[0][1] == {"action": "pause"}


async def test_resume_sends_resume(fake, make):
    fake.displays = [display(paused=True)]
    fake.on_post = lambda p, b: fake.displays.__setitem__(
        0, display(paused=False, updated="2026-01-01T10:00:09Z")
    )
    _, _, s = await call(make(), "set_paused", paused=False)
    assert fake.posts[0][1] == {"action": "resume"} and s["status"] == "confirmed"


async def test_show_artwork_body(fake, make):
    await call(make(), "show_artwork", artwork_id=42)
    assert fake.posts == [("/displays/living_room/show", {"artwork_id": 42})]


async def test_set_playlist_by_name_and_id(fake, make):
    await call(make(), "set_playlist", playlist="impressionists")
    await call(make(), "set_playlist", playlist="3")
    assert [b for _, b in fake.posts] == [{"action": "set_playlist", "playlist_id": 3}] * 2


async def test_set_playlist_no_match_lists_names_without_personal(fake, make):
    err, text, _ = await call(make(), "set_playlist", playlist="Jazz")
    assert err and "Impressionists" in text and "Family 2025" not in text
    assert fake.posts == []


async def test_set_playlist_personal_name_is_treated_as_unknown(fake, make):
    err, text, _ = await call(make(), "set_playlist", playlist="family 2025")
    assert err and "Impressionists" in text and fake.posts == []


async def test_personal_playlist_allowed_when_enabled(fake, make):
    err, _, _ = await call(
        make(PIERIA_INCLUDE_PERSONAL="1"), "set_playlist", playlist="Family 2025"
    )
    assert not err and fake.posts[0][1]["playlist_id"] == 4


# ---- feature detection and scopes ------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "args", "feature"),
    [
        ("set_paused", {"paused": True}, "pause"),
        ("show_artwork", {"artwork_id": 1}, "show"),
        ("set_quiet", {"mode": "on"}, "quiet"),
    ],
)
async def test_missing_feature(fake, make, tool, args, feature):
    fake.info["api_features"] = [f for f in ["pause", "show", "quiet"] if f != feature]
    err, text, _ = await call(make(), tool, **args)
    assert err and "does not support" in text and "Update Pieria" in text
    assert fake.posts == []


async def test_read_only_token_gets_clear_message(fake, make):
    fake.info["token_scopes"] = ["read"]
    err, text, _ = await call(make(), "skip_artwork")
    assert err and "no 'control' scope" in text and fake.posts == []


# ---- error mapping ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code", "expect"),
    [
        (401, "unauthorized", "rejected the token"),
        (403, "insufficient_scope", "both 'read' and 'control'"),
        (404, "not_found", "Not found"),
        (409, "not_live", "not live"),
        (409, "unsupported_for_kind", "needs a live canvas"),
        (422, "validation_error", "rejected the request: bad thing"),
        (422, "unknown_playlist", "does not know that playlist"),
        (500, "internal_error", "internal error"),
        (418, "teapot", "HTTP 418"),
    ],
)
async def test_error_codes(fake, make, status, code, expect):
    fake.err("POST", "/displays/living_room/commands", status, code, "bad thing")
    err, text, _ = await call(make(), "skip_artwork")
    assert err and expect in text
    assert TOKEN not in text and "Traceback" not in text


async def test_unauthorized_on_read(fake, make):
    fake.err("GET", "/displays", 401, "unauthorized")
    err, text, _ = await call(make(), "list_displays")
    assert err and "rejected the token" in text


async def test_connection_failure_and_timeout(fake):
    import httpx2

    def boom(exc):
        def h(req):
            raise exc

        return httpx2.MockTransport(h)

    for exc, expect in [
        (httpx2.ConnectError("refused " + TOKEN), "Cannot reach Pieria"),
        (httpx2.ReadTimeout("slow " + TOKEN), "did not answer within 10 s"),
    ]:
        server = srv.build_server(ENV, boom(exc))
        err, text, _ = await call(server, "list_displays")
        assert err and expect in text and TOKEN not in text


async def test_unexpected_exception_is_scrubbed(fake, caplog):
    import httpx2

    def h(req):
        raise RuntimeError("secret " + TOKEN)

    server = srv.build_server(ENV, httpx2.MockTransport(h))
    with caplog.at_level(logging.DEBUG):
        err, text, _ = await call(server, "list_displays")
    assert err and "RuntimeError" in text and TOKEN not in text
    assert TOKEN not in caplog.text


async def test_non_json_reply(fake, make):
    fake.errors[("GET", "/displays")] = (200, "<html>router login</html>")
    err, text, _ = await call(make(), "list_displays")
    assert err and "not with JSON" in text


async def test_non_pieria_error_body(fake, make):
    fake.errors[("GET", "/displays")] = (502, "<html>bad gateway</html>")
    err, text, _ = await call(make(), "list_displays")
    assert err and "without a Pieria error body" in text


async def test_redirect_not_followed(fake):
    import httpx2

    seen = []

    def h(req):
        seen.append(str(req.url))
        if req.url.host == "pieria.test":
            return httpx2.Response(302, headers={"location": "http://evil.test/api/v1/displays"})
        return httpx2.Response(200, json=[])

    server = srv.build_server(ENV, httpx2.MockTransport(h))
    err, text, _ = await call(server, "list_displays")
    assert err and "redirect" in text and "not followed" in text
    assert seen == ["http://pieria.test:8000/api/v1/playlists"]  # one request, no hop
    assert TOKEN not in text


async def test_error_text_scrubs_token_from_server_message(fake, make):
    fake.err("POST", "/displays/living_room/commands", 422, "validation_error", f"oops {TOKEN}")
    err, text, _ = await call(make(), "skip_artwork")
    assert err and TOKEN not in text


# ---- privacy ---------------------------------------------------------------------------------

PERSONAL = art(7, "Mum at the beach", personal=True, artist="Josh")


async def test_search_withholds_personal(fake, make):
    fake.search = {"query": "beach", "total": 3, "items": [art(1), PERSONAL, art(2, "Sea")]}
    _, _, s = await call(make(), "search_library", query="beach")
    assert [r["id"] for r in s["results"]] == [1, 2]
    assert s["withheld_personal"] == 1 and "1 personal photo" in s["note"]
    assert "Mum" not in str(s)


async def test_search_includes_personal_when_enabled(fake, make):
    fake.search = {"query": "beach", "total": 2, "items": [art(1), PERSONAL]}
    _, _, s = await call(make(PIERIA_INCLUDE_PERSONAL="true"), "search_library", query="beach")
    assert len(s["results"]) == 2 and s["withheld_personal"] == 0


async def test_search_limit_bounds_and_params(fake, make):
    err, _, _ = await call(make(), "search_library", query="x", limit=51)
    assert err
    await call(make(), "search_library", query="  monet  ", limit=50)
    q = fake.requests[-1].url.params
    assert q["q"] == "monet" and q["limit"] == "50"


async def test_search_no_match_hint(fake, make):
    _, _, s = await call(make(), "search_library", query="zzz")
    assert "Every word must match" in s["note"]


async def test_now_playing_and_list_hide_personal(fake, make):
    fake.displays = [display(artwork=PERSONAL, playlist="Family 2025", playlist_id=4)]
    for tool in ("now_playing", "list_displays"):
        err, text, _ = await call(make(), tool)
        assert not err
        for leak in ("Mum at the beach", "Josh", "/artworks/7", "Family 2025"):
            assert leak not in text, (tool, leak)
        assert "a personal photo" in text
    assert not [r for r in fake.requests if r.url.path == "/api/v1/artworks/7"]


async def test_playlist_name_masked_by_name_even_without_id(fake, make):
    fake.displays = [display(artwork=art(1), playlist="family 2025", playlist_id=None)]
    _, text, _ = await call(make(), "list_displays")
    assert "family 2025" not in text.lower()


async def test_personal_shown_when_enabled(fake, make):
    fake.displays = [display(artwork=PERSONAL, playlist="Family 2025", playlist_id=4)]
    _, text, _ = await call(make(PIERIA_INCLUDE_PERSONAL="1"), "list_displays")
    assert "Mum at the beach" in text and "Family 2025" in text


async def test_get_placard_refuses_personal(fake, make):
    fake.artworks[7] = {**PERSONAL, "placard": "private", "license": {}}
    err, text, _ = await call(make(), "get_placard", artwork_id=7)
    assert err and "personal photo" in text
    assert "Mum" not in text and "private" not in text
    err, _, s = await call(make(PIERIA_INCLUDE_PERSONAL="1"), "get_placard", artwork_id=7)
    assert not err and s["title"] == "Mum at the beach"


async def test_list_playlists_leaves_out_personal(fake, make):
    _, text, s = await call(make(), "list_playlists")
    assert s["playlists"] == [{"id": 3, "name": "Impressionists", "count": 40}]
    assert "Family" not in text


async def test_command_result_does_not_leak_personal_playlist(fake, make):
    fake.displays = [display(playlist="Family 2025", playlist_id=4, artwork=PERSONAL)]
    fake.on_post = lambda p, b: fake.displays.__setitem__(
        0,
        display(
            playlist="Family 2025", playlist_id=4, artwork=PERSONAL, updated="2026-01-01T11:00:00Z"
        ),
    )
    err, text, _ = await call(make(), "skip_artwork")
    assert not err and "Family" not in text and "Mum" not in text


async def test_error_messages_do_not_leak_personal_names(fake, make):
    fake.displays = [
        display("Family 2025 frame", artwork=PERSONAL, playlist="Family 2025", playlist_id=4),
        display("b"),
    ]
    err, text, _ = await call(make(), "set_playlist", playlist="Jazz", display="b")
    assert err and "Family" not in text
    fake.err("POST", "/displays/b/commands", 409, "not_live", "Family 2025 is down")
    err, text, _ = await call(make(), "set_playlist", playlist="Impressionists", display="b")
    assert err and "Family" not in text


# ---- get_placard, quiet ----------------------------------------------------------------------


async def test_get_placard_full(fake, make):
    fake.artworks[1]["license"] = {
        "id": "CC-BY-4.0",
        "name": "CC BY 4.0",
        "requires_attribution": True,
        "attribution": "Credit line",
        "attribution_url": "https://x.test/a",
    }
    _, _, s = await call(make(), "get_placard", artwork_id=1)
    assert s["license"]["credit"] == "Credit line" and s["license"]["requires_attribution"]
    assert s["placard"].startswith("Painted")


async def test_get_placard_not_found(fake, make):
    err, text, _ = await call(make(), "get_placard", artwork_id=999)
    assert err and "artwork 999" in text


async def test_set_quiet_for_minutes_converts_to_utc(fake, make, monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(srv, "_now", lambda: datetime(2026, 5, 1, 22, 30, 15, 999, tzinfo=UTC))
    err, _, s = await call(make(), "set_quiet", mode="on", for_minutes=90)
    assert not err
    assert fake.posts[-1][0] == "/quiet"
    assert fake.posts[-1][1]["until"] == "2026-05-02T00:00:15Z"
    assert "60 s" in s["message"]


async def test_set_quiet_auto_ignores_minutes_and_validates(fake, make):
    _, _, s = await call(make(), "set_quiet", mode="auto", for_minutes=10)
    assert fake.posts[-1] == ("/quiet", {"mode": "auto"}) and "ignored" in s["message"]
    err, _, _ = await call(make(), "set_quiet", mode="on", for_minutes=0)
    assert err
    err, _, _ = await call(make(), "set_quiet", mode="maybe")
    assert err


async def test_unknown_response_fields_and_enums_tolerated(fake, make):
    fake.displays = [display(kind="hologram")]
    err, _, s = await call(make(), "list_displays")
    assert not err and s["displays"][0]["kind"] == "hologram"


def test_display_id_is_escaped_in_the_path():
    from pieria_mcp.server import _path

    assert _path({"id": "den/../x?y"}) == "displays/den%2F..%2Fx%3Fy"
