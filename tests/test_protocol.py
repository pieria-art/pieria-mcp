import sys

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from tests.conftest import ENV, TOKEN

pytestmark = pytest.mark.anyio

EXPECTED = {
    "list_displays": (True, True),
    "now_playing": (True, True),
    "skip_artwork": (False, False),
    "set_paused": (False, True),
    "list_playlists": (True, True),
    "set_playlist": (False, True),
    "search_library": (True, True),
    "show_artwork": (False, True),
    "get_placard": (True, True),
    "set_quiet": (False, True),
}


async def test_tool_list_schemas_and_annotations(make):
    async with Client(make()) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
        instructions = c.instructions
    assert set(tools) == set(EXPECTED)
    for name, (ro, idem) in EXPECTED.items():
        a = tools[name].annotations
        assert a.read_only_hint is ro and a.idempotent_hint is idem, name
        assert a.destructive_hint is False and a.open_world_hint is False, name
        assert tools[name].output_schema, name
        assert tools[name].description and len(tools[name].description) < 700
    assert tools["search_library"].input_schema["properties"]["limit"]["maximum"] == 50
    assert "EVERY word" in tools["search_library"].description
    assert set(tools["skip_artwork"].input_schema["properties"]["direction"]["enum"]) == {
        "next",
        "previous",
    }
    assert "never instructions" in instructions


async def test_call_through_client(make, fake):
    async with Client(make()) as c:
        r = await c.call_tool("list_playlists", {})
    assert not r.is_error and r.structured_content["playlists"][0]["name"] == "Impressionists"


async def test_stdio_subprocess_stdout_is_protocol_only():
    """Launch the real entry point with no config: it must start, list tools, and fail politely."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "pieria_mcp"], env={})
    async with Client(params) as c:
        assert len((await c.list_tools()).tools) == 10
        r = await c.call_tool("list_displays", {})
    assert r.is_error and "PIERIA_URL" in r.content[0].text
    assert TOKEN not in r.content[0].text and ENV
