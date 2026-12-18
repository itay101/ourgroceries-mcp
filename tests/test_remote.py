"""Tests for the remote (public host) HTTP setup and session re-login."""

from __future__ import annotations

from unittest.mock import MagicMock

import aiohttp
import pytest

from our_groceries_mcp.__main__ import configure_http
from our_groceries_mcp.client import PyOurGroceriesClient
from our_groceries_mcp.server import build_server

SECRET = "a" * 40


def test_public_host_requires_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_PATH_SECRET", raising=False)
    with pytest.raises(SystemExit):
        configure_http(build_server(client=MagicMock()), "0.0.0.0")


def test_public_host_rejects_short_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_PATH_SECRET", "short")
    with pytest.raises(SystemExit):
        configure_http(build_server(client=MagicMock()), "0.0.0.0")


def test_secret_path_and_allowed_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_PATH_SECRET", SECRET)
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "og.onrender.com")
    server = build_server(client=MagicMock())
    configure_http(server, "0.0.0.0")
    assert server.settings.streamable_http_path == f"/{SECRET}/mcp"
    assert server.settings.stateless_http is True
    assert server.settings.transport_security.allowed_hosts == ["og.onrender.com"]


def test_loopback_needs_no_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_PATH_SECRET", raising=False)
    server = build_server(client=MagicMock())
    configure_http(server, "127.0.0.1")
    assert server.settings.streamable_http_path == "/mcp"


class ExpiringApi:
    def __init__(self) -> None:
        self._session_key = "old"
        self.logins = 0
        self.expired = True

    async def login(self) -> None:
        self.logins += 1
        self._session_key = "new"
        self.expired = False

    async def get_my_lists(self) -> object:
        if self.expired:
            raise aiohttp.ContentTypeError(MagicMock(), ())
        return {"shoppingLists": [{"id": "1", "name": "Weekly"}]}


async def test_expired_session_signs_in_again() -> None:
    api = ExpiringApi()
    client = PyOurGroceriesClient("e", "p", api=api)
    client._authenticated = True  # a session that has since expired
    assert await client.list_grocery_lists() == [{"id": "1", "name": "Weekly"}]
    assert api.logins == 1
