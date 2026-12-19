"""Configuration, read from environment variables only."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

TOKEN_HELP = (
    "Create a token in Pieria under Admin -> Settings -> API & Integrations, tick both "
    "'read' and 'control', and set it as PIERIA_TOKEN in this MCP server's environment."
)
URL_HELP = (
    "Set PIERIA_URL in this MCP server's environment to your Pieria server, "
    "for example http://pieria.local:8000"
)

_TRUE = {"1", "true", "yes", "on"}


def normalize_url(raw: str) -> str:
    """Return the API v1 base URL for a user-supplied server URL.

    Accepts the server root with or without a trailing slash, or the full /api/v1 URL.
    Raises ValueError for anything that is not an http(s) URL with a host.
    """
    url = raw.strip().rstrip("/")
    if url.lower().endswith("/api/v1"):
        url = url[: -len("/api/v1")].rstrip("/")
    scheme, sep, rest = url.partition("://")
    if not sep or scheme.lower() not in ("http", "https") or not rest or rest.startswith("/"):
        raise ValueError("PIERIA_URL must start with http:// or https:// and name a host")
    if "@" in rest.partition("/")[0]:
        raise ValueError("PIERIA_URL must not contain a user name or password")
    if "?" in url or "#" in url:
        raise ValueError("PIERIA_URL must not contain a query string or fragment")
    return f"{scheme.lower()}://{rest}/api/v1"


@dataclass(frozen=True)
class Config:
    base_url: str | None = None
    token: str | None = field(default=None, repr=False)
    display: str | None = None
    include_personal: bool = False
    problem: str | None = None  # what is wrong with the configuration, if anything

    @property
    def origin(self) -> str:
        """Server address for messages (never contains the token)."""
        return (self.base_url or "").removesuffix("/api/v1")


def load_config(env: Mapping[str, str]) -> Config:
    raw_url = (env.get("PIERIA_URL") or "").strip()
    token = (env.get("PIERIA_TOKEN") or "").strip() or None
    display = (env.get("PIERIA_DISPLAY") or "").strip() or None
    include = (env.get("PIERIA_INCLUDE_PERSONAL") or "").strip().lower() in _TRUE
    base_url = None
    problems: list[str] = []
    if not raw_url:
        problems.append(f"PIERIA_URL is not set. {URL_HELP}.")
    else:
        try:
            base_url = normalize_url(raw_url)
        except ValueError as exc:
            problems.append(f"PIERIA_URL is invalid: {exc}. {URL_HELP}.")
    if token is None:
        problems.append(f"PIERIA_TOKEN is not set. {TOKEN_HELP}")
    return Config(
        base_url=base_url,
        token=token,
        display=display,
        include_personal=include,
        problem=" ".join(problems) or None,
    )
