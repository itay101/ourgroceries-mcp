"""MCP tool surface for a configured OurGroceries account."""

from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from .client import GroceriesClient, GroceriesError, PyOurGroceriesClient


_MISSING_CREDENTIALS_MESSAGE = "OurGroceries credentials are not configured."
_REQUEST_FAILED_MESSAGE = "Unable to complete the OurGroceries request."

_READ_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
)
_ADD_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
)
_COMPLETE_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=True,
)
_DESTRUCTIVE_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
)


def build_server(client: GroceriesClient | None = None) -> FastMCP:
    """Build an MCP server bound to *client* or a lazily configured default."""

    resolved_client = client
    server = FastMCP("OurGroceries")

    def get_client() -> GroceriesClient:
        nonlocal resolved_client

        if resolved_client is not None:
            return resolved_client

        email = os.environ.get("OURGROCERIES_EMAIL")
        password = os.environ.get("OURGROCERIES_PASSWORD")
        if not email or not password:
            raise GroceriesError(_MISSING_CREDENTIALS_MESSAGE)

        resolved_client = PyOurGroceriesClient(email, password)
        return resolved_client

    async def invoke(method_name: str, *args: object, **kwargs: object) -> Any:
        """Call the adapter without leaking credentials or upstream failures."""

        try:
            method = getattr(get_client(), method_name)
            return await method(*args, **kwargs)
        except GroceriesError as error:
            message = str(error) or _REQUEST_FAILED_MESSAGE
            raise ValueError(message) from None
        except Exception:
            raise ValueError(_REQUEST_FAILED_MESSAGE) from None

    @server.tool(name="list_grocery_lists", annotations=_READ_ANNOTATIONS)
    async def list_grocery_lists() -> list[dict[str, object]]:
        """List grocery lists available in the configured OurGroceries account."""

        return await invoke("list_grocery_lists")

    @server.tool(name="get_items", annotations=_READ_ANNOTATIONS)
    async def get_items(list_name: str) -> list[dict[str, object]]:
        """Return the items in a grocery list selected by case-insensitive exact name."""

        return await invoke("get_items", list_name)

    @server.tool(name="add_item", annotations=_ADD_ANNOTATIONS)
    async def add_item(
        list_name: str,
        item: str,
        quantity: str | None = None,
        note: str | None = None,
    ) -> dict[str, object]:
        """Immediately add an item to a grocery list, optionally with quantity and note."""

        return await invoke("add_item", list_name, item, quantity=quantity, note=note)

    @server.tool(name="complete_item", annotations=_COMPLETE_ANNOTATIONS)
    async def complete_item(
        list_name: str,
        item: str,
        confirm: bool = False,
    ) -> dict[str, object]:
        """Preview or, with confirmation, mark a matching grocery item as complete."""

        return await invoke("complete_item", list_name, item, confirm=confirm)

    @server.tool(name="remove_item", annotations=_DESTRUCTIVE_ANNOTATIONS)
    async def remove_item(
        list_name: str,
        item: str,
        confirm: bool = False,
    ) -> dict[str, object]:
        """Preview or, with confirmation, permanently remove a matching grocery item."""

        return await invoke("remove_item", list_name, item, confirm=confirm)

    @server.tool(name="move_item", annotations=_DESTRUCTIVE_ANNOTATIONS)
    async def move_item(
        source_list: str,
        destination_list: str,
        item: str,
        confirm: bool = False,
    ) -> dict[str, object]:
        """Preview or, with confirmation, move an item between grocery lists."""

        return await invoke(
            "move_item",
            source_list,
            destination_list,
            item,
            confirm=confirm,
        )

    @server.custom_route("/healthz", methods=["GET"])
    async def healthz(_request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    return server


mcp = build_server()


__all__ = ["build_server", "mcp"]
