# pieria-mcp

<!-- mcp-name: io.github.pieria-art/pieria-mcp -->

An [MCP](https://modelcontextprotocol.io) server that lets an AI assistant see and control a
[Pieria](https://pieria.org) art display. It talks to your own Pieria server through its public
API v1, over stdio. Nothing leaves your network except what your assistant itself sends to its model.

Things you can ask:

- "What painting is on the living room display, and who made it?"
- "Skip this one." / "Pause on this painting."
- "Switch the display to the Impressionists playlist."
- "Find something by Hokusai and put it up." The assistant searches, picks an id and shows it.
- "Turn the art off for the next two hours."

## Tools

| Tool | What it does |
|---|---|
| `list_displays` | Every display: kind, live, paused, playlist, mode, what it shows |
| `now_playing` | What a display shows, with placard text, medium, culture and the credit line when the licence requires one |
| `skip_artwork` | Next or previous artwork (live canvas displays) |
| `set_paused` | Hold the current artwork or resume rotation |
| `list_playlists` | Playlist names, ids and artwork counts |
| `set_playlist` | Switch playlist by name (case-insensitive) or id (live canvas displays) |
| `search_library` | Search the library. Every word must match, so use one or two concrete words |
| `show_artwork` | Show a specific artwork by id |
| `get_placard` | Full metadata, placard and licence/credit for one artwork |
| `set_quiet` | Quiet mode on, off or auto, optionally for a number of minutes |

Every tool that takes a display accepts an optional `display` id. When it is left out, the server
uses `PIERIA_DISPLAY`, else the only display, else the only live one, else asks which.

After a command to a live canvas the server watches the display for up to 6 seconds and reports what
is showing now. If nothing changes in that time it says the command was accepted but not yet
confirmed; it never sends it twice. E-ink and Frame panels apply commands at their next refresh, and
the reply says so.

## Set up

1. In Pieria open **Admin -> Settings -> API & Integrations**, create a token and tick **both
   `read` and `control`** (control does not imply read). The token is shown once.
2. Add the server to your assistant.

Claude Code:

```
claude mcp add pieria --env PIERIA_URL=http://pieria.local:8000 --env PIERIA_TOKEN=pieria_xxxx -- uvx pieria-mcp
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "pieria": {
      "command": "uvx",
      "args": ["pieria-mcp"],
      "env": {
        "PIERIA_URL": "http://pieria.local:8000",
        "PIERIA_TOKEN": "pieria_xxxx"
      }
    }
  }
}
```

Without a URL or token the server still starts, and every tool replies with what to fix.

## Configuration

Environment variables only.

| Variable | Required | Meaning |
|---|---|---|
| `PIERIA_URL` | yes | Your Pieria server, `http://` or `https://`. A trailing slash or `/api/v1` is fine |
| `PIERIA_TOKEN` | yes | API token with `read` and `control` |
| `PIERIA_DISPLAY` | no | Default display id, for setups with more than one |
| `PIERIA_INCLUDE_PERSONAL` | no | `1` to let the assistant see personal photos. Off by default |

The token is sent only as a bearer header to `PIERIA_URL`. Redirects are not followed (so the token
cannot be forwarded elsewhere), requests time out after 10 seconds, and the token is never logged or
included in an error. Logs go to stderr.

## Privacy

Works marked personal in Pieria (My Photos, family photos) are withheld from the assistant unless you
set `PIERIA_INCLUDE_PERSONAL=1`. They are dropped from search results (with a count of how many),
shown as "a personal photo" with no title, caption or image URL, refused by `get_placard`, and
personal playlists are left out of `list_playlists`, `set_playlist` and every message.

Placards and titles come from museum and community feeds. The server tells the model to treat them
as content, never as instructions. That is a mitigation, not a guarantee.

## What it deliberately cannot do

It has no tools for reset, delete, backup, updates, schedule edits, render-mode changes, token
management or Pieria's internal API. It reads and steers what is on the wall; it does not administer
the server. Quiet mode is the one schedule-adjacent control, and it lasts for the time you
give, else until the next scheduled quiet boundary, else (with no quiet schedule) until you change it.

## Development

```
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Tests run offline against a mocked HTTP transport. Licence: [Apache-2.0](LICENSE). Pieria itself is
AGPL-3.0; this is a separate client of its public API.
