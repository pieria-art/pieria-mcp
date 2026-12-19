"""Small async client for Pieria API v1. Maps every failure to a short, actionable message."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx2
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__
from .config import TOKEN_HELP, Config

log = logging.getLogger("pieria_mcp")

TIMEOUT_S = 10.0
INFO_TTL_S = 300.0


class PieriaError(ToolError):
    """An anticipated failure; the message is safe to show to the model (no token)."""


def _safe_code(code: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "", str(code))[:40] or "unknown"


class PieriaClient:
    def __init__(self, config: Config, transport: httpx2.AsyncBaseTransport | None = None):
        self._config = config
        self._http: httpx2.AsyncClient | None = None
        self._transport = transport
        self._info: tuple[float, dict[str, Any]] | None = None

    # -- plumbing ---------------------------------------------------------------------------

    def _scrub(self, text: str) -> str:
        token = self._config.token
        return text.replace(token, "[token]") if token else text

    def _client(self) -> httpx2.AsyncClient:
        cfg = self._config
        if cfg.problem or not cfg.base_url or not cfg.token:
            raise PieriaError(f"pieria-mcp is not configured. {cfg.problem}")
        if self._http is None:
            self._http = httpx2.AsyncClient(
                base_url=cfg.base_url + "/",
                headers={
                    "Authorization": f"Bearer {cfg.token}",
                    "Accept": "application/json",
                    "User-Agent": f"pieria-mcp/{__version__}",
                },
                timeout=TIMEOUT_S,
                follow_redirects=False,
                transport=self._transport,
            )
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        what: str = "that item",
    ) -> Any:
        """Call the API and return decoded JSON. Raises PieriaError on every failure.

        `what` names the missing thing in a 404 message ("display 'x'", "artwork 42").
        """
        client = self._client()
        try:
            resp = await client.request(method, path.lstrip("/"), json=json, params=params)
        except httpx2.TimeoutException:
            raise PieriaError(
                f"Pieria at {self._config.origin} did not answer within {TIMEOUT_S:.0f} s. "
                "Check that the server is running and PIERIA_URL is right."
            ) from None
        except httpx2.TransportError:
            raise PieriaError(
                f"Cannot reach Pieria at {self._config.origin}. Check that the server is "
                "running, the machine is on the same network, and PIERIA_URL is right."
            ) from None
        except PieriaError:
            raise
        except Exception as exc:  # never let a traceback (or anything with the token) escape
            log.warning("unexpected %s talking to Pieria", type(exc).__name__)
            raise PieriaError(f"Unexpected {type(exc).__name__} while talking to Pieria.") from None
        return self._decode(resp, what)

    def _decode(self, resp: httpx2.Response, what: str) -> Any:
        status = resp.status_code
        if 300 <= status < 400:
            raise PieriaError(
                f"Pieria answered with a redirect (HTTP {status}); it was not followed because "
                "the token must not be sent elsewhere. Point PIERIA_URL at the final address "
                "(for example use https:// if the server redirects to it)."
            )
        try:
            data = resp.json()
        except ValueError:
            data = None
        if 200 <= status < 300:
            if data is None:
                raise PieriaError(
                    f"{self._config.origin} answered HTTP {status} but not with JSON. It does not "
                    "look like a Pieria API; check PIERIA_URL."
                )
            return data
        err = data.get("error") if isinstance(data, dict) else None
        if not isinstance(err, dict):
            raise PieriaError(
                f"{self._config.origin} answered HTTP {status} without a Pieria error body. "
                "It may not be a Pieria server, or a proxy is in the way; check PIERIA_URL."
            )
        code = _safe_code(err.get("code"))
        message = self._scrub(str(err.get("message") or ""))[:200]
        raise PieriaError(self._error_text(status, code, message, what))

    @staticmethod
    def _error_text(status: int, code: str, message: str, what: str) -> str:
        if code == "unauthorized" or status == 401:
            return (
                "Pieria rejected the token (missing, wrong or revoked). "
                f"Make a new one and update PIERIA_TOKEN. {TOKEN_HELP}"
            )
        if code == "insufficient_scope" or status == 403:
            return (
                "The token is valid but lacks a scope this needs. Scopes are independent: tick "
                "both 'read' and 'control' when creating the token "
                "(Admin -> Settings -> API & Integrations)."
            )
        if code == "not_found" or status == 404:
            return f"Not found: {what}."
        if code == "not_live":
            return (
                "That display is not live (not checking in), so nothing was queued. Check that "
                "it is powered on and its browser is open on Pieria, then try again."
            )
        if code == "unsupported_for_kind":
            return (
                "That action needs a live canvas display. E-ink and Frame displays only support "
                "pause, resume and show_artwork."
            )
        if code in ("validation_error", "unknown_playlist") or status == 422:
            if code == "unknown_playlist":
                return "Pieria does not know that playlist. Use list_playlists for valid names."
            return f"Pieria rejected the request: {message or 'invalid value'}."
        if status >= 500:
            return "Pieria had an internal error. It is safe to try again later."
        return f"Pieria answered HTTP {status} (error code '{code}')."

    # -- feature detection ------------------------------------------------------------------

    async def info(self) -> dict[str, Any]:
        now = time.monotonic()
        if self._info is None or now - self._info[0] > INFO_TTL_S:
            data = await self.request("GET", "info")
            if not isinstance(data, dict):
                raise PieriaError("Pieria returned an unexpected /info reply; check PIERIA_URL.")
            self._info = (now, data)
        return self._info[1]

    async def require_feature(self, feature: str, what: str) -> None:
        info = await self.info()
        if feature not in (info.get("api_features") or []):
            raise PieriaError(
                f"This Pieria server (version {info.get('version', 'unknown')}) does not support "
                f"{what}. Update Pieria to use it."
            )

    async def require_control(self) -> None:
        info = await self.info()
        scopes = info.get("token_scopes")
        if isinstance(scopes, list) and "control" not in scopes:
            raise PieriaError(
                "This token has no 'control' scope, so it cannot send commands. Make a new token "
                "with both 'read' and 'control' (Admin -> Settings -> API & Integrations)."
            )
