"""Stable adapter around the unofficial ``ourgroceries`` package."""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

import aiohttp
from ourgroceries import OurGroceries


class GroceriesError(RuntimeError):
    """A safe, user-facing OurGroceries error."""


class GroceriesClient(Protocol):
    """Operations exposed by the MCP tool layer."""

    async def list_grocery_lists(self) -> list[dict[str, object]]: ...

    async def get_items(self, list_name: str) -> list[dict[str, object]]: ...

    async def add_item(
        self,
        list_name: str,
        item: str,
        quantity: str | None = None,
        note: str | None = None,
    ) -> dict[str, object]: ...

    async def complete_item(
        self, list_name: str, item: str, confirm: bool = False
    ) -> dict[str, object]: ...

    async def remove_item(
        self, list_name: str, item: str, confirm: bool = False
    ) -> dict[str, object]: ...

    async def move_item(
        self,
        source_list: str,
        destination_list: str,
        item: str,
        confirm: bool = False,
    ) -> dict[str, object]: ...


class PyOurGroceriesClient:
    """Translate the unofficial package's payloads into a small stable interface."""

    def __init__(self, email: str, password: str, *, api: Any | None = None) -> None:
        if not email or not password:
            raise GroceriesError("OurGroceries credentials are not configured.")
        self._api = api if api is not None else OurGroceries(email, password)
        self._authenticated = False
        self._login_lock = asyncio.Lock()

    async def _ensure_authenticated(self) -> None:
        if self._authenticated:
            return
        async with self._login_lock:
            if self._authenticated:
                return
            try:
                await self._api.login()
            except Exception:
                raise GroceriesError("OurGroceries authentication failed.") from None
            self._authenticated = True

    async def _call(self, method: str, *args: object, **kwargs: object) -> Any:
        await self._ensure_authenticated()
        try:
            return await getattr(self._api, method)(*args, **kwargs)
        except GroceriesError:
            raise
        except aiohttp.ContentTypeError:
            # An expired session gets an HTML page instead of JSON, so the
            # request was not applied. Sign in again and retry once.
            await self._relogin()
        except Exception:
            raise GroceriesError("OurGroceries request failed.") from None
        try:
            return await getattr(self._api, method)(*args, **kwargs)
        except Exception:
            raise GroceriesError("OurGroceries request failed.") from None

    async def _relogin(self) -> None:
        async with self._login_lock:
            self._authenticated = False
            if hasattr(self._api, "_session_key"):
                self._api._session_key = None
        await self._ensure_authenticated()

    @staticmethod
    def _required(value: str, label: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise GroceriesError(f"{label} must not be empty.")
        return cleaned

    async def list_grocery_lists(self) -> list[dict[str, object]]:
        payload = await self._call("get_my_lists")
        if (
            not isinstance(payload, dict)
            or "shoppingLists" not in payload
            or not isinstance(payload["shoppingLists"], list)
        ):
            raise GroceriesError("OurGroceries returned an unexpected lists response.")
        raw_lists = payload["shoppingLists"]
        lists = [
            {"id": entry["id"], "name": entry["name"]}
            for entry in raw_lists
            if isinstance(entry, dict) and "id" in entry and "name" in entry
        ]
        return sorted(lists, key=lambda entry: str(entry["name"]).casefold())

    async def _resolve_list(self, list_name: str) -> dict[str, object]:
        requested = self._required(list_name, "List name")
        matches = [
            entry
            for entry in await self.list_grocery_lists()
            if str(entry["name"]).casefold() == requested.casefold()
        ]
        if not matches:
            raise GroceriesError(f"Grocery list '{requested}' was not found.")
        if len(matches) > 1:
            raise GroceriesError(f"Grocery list name '{requested}' is ambiguous.")
        return matches[0]

    async def _get_list_payload(self, grocery_list: dict[str, object]) -> dict[str, Any]:
        payload = await self._call("get_list_items", str(grocery_list["id"]))
        if not isinstance(payload, dict) or not isinstance(payload.get("list"), dict):
            raise GroceriesError("OurGroceries returned an unexpected list response.")
        return payload["list"]

    @staticmethod
    def _normalize_item(entry: dict[str, Any]) -> dict[str, object]:
        return {
            "id": entry.get("id", ""),
            "name": entry.get("name", entry.get("value", "")),
            "completed": bool(entry.get("crossedOff", entry.get("crossedOffAt", False))),
            "category_id": entry.get("categoryId"),
            "note": entry.get("note"),
        }

    async def _items_for(self, grocery_list: dict[str, object]) -> list[dict[str, object]]:
        payload = await self._get_list_payload(grocery_list)
        raw_items = payload.get("items", [])
        if not isinstance(raw_items, list):
            raise GroceriesError("OurGroceries returned an unexpected item response.")
        return [self._normalize_item(entry) for entry in raw_items if isinstance(entry, dict)]

    async def get_items(self, list_name: str) -> list[dict[str, object]]:
        grocery_list = await self._resolve_list(list_name)
        return await self._items_for(grocery_list)

    async def _resolve_item(
        self, grocery_list: dict[str, object], item_name: str
    ) -> dict[str, object]:
        requested = self._required(item_name, "Item name")
        matches = [
            item
            for item in await self._items_for(grocery_list)
            if str(item["name"]).casefold() == requested.casefold()
        ]
        if not matches:
            raise GroceriesError(
                f"Item '{requested}' was not found in '{grocery_list['name']}'."
            )
        if len(matches) > 1:
            raise GroceriesError(
                f"Item name '{requested}' is ambiguous in '{grocery_list['name']}'."
            )
        return matches[0]

    @staticmethod
    def _item_note(quantity: str | None, note: str | None) -> str | None:
        parts: list[str] = []
        if quantity is not None and quantity.strip():
            parts.append(f"Quantity: {quantity.strip()}")
        if note is not None and note.strip():
            parts.append(note.strip())
        return " | ".join(parts) or None

    async def add_item(
        self,
        list_name: str,
        item: str,
        quantity: str | None = None,
        note: str | None = None,
    ) -> dict[str, object]:
        grocery_list = await self._resolve_list(list_name)
        item_name = self._required(item, "Item name")
        item_note = self._item_note(quantity, note)
        await self._call(
            "add_item_to_list",
            str(grocery_list["id"]),
            item_name,
            auto_category=True,
            note=item_note,
        )
        return {
            "action": "add",
            "list": grocery_list["name"],
            "item": item_name,
            "note": item_note,
            "confirmed": True,
        }

    @staticmethod
    def _preview(action: str, list_name: object, item_name: object) -> dict[str, object]:
        return {
            "action": action,
            "list": list_name,
            "item": item_name,
            "confirmed": False,
            "requires_confirmation": True,
        }

    async def complete_item(
        self, list_name: str, item: str, confirm: bool = False
    ) -> dict[str, object]:
        grocery_list = await self._resolve_list(list_name)
        grocery_item = await self._resolve_item(grocery_list, item)
        if not confirm:
            return self._preview("complete", grocery_list["name"], grocery_item["name"])
        await self._call(
            "toggle_item_crossed_off",
            str(grocery_list["id"]),
            str(grocery_item["id"]),
            cross_off=True,
        )
        return {
            "action": "complete",
            "list": grocery_list["name"],
            "item": grocery_item["name"],
            "confirmed": True,
        }

    async def remove_item(
        self, list_name: str, item: str, confirm: bool = False
    ) -> dict[str, object]:
        grocery_list = await self._resolve_list(list_name)
        grocery_item = await self._resolve_item(grocery_list, item)
        if not confirm:
            return self._preview("remove", grocery_list["name"], grocery_item["name"])
        await self._call(
            "remove_item_from_list",
            str(grocery_list["id"]),
            str(grocery_item["id"]),
        )
        return {
            "action": "remove",
            "list": grocery_list["name"],
            "item": grocery_item["name"],
            "confirmed": True,
        }

    async def move_item(
        self,
        source_list: str,
        destination_list: str,
        item: str,
        confirm: bool = False,
    ) -> dict[str, object]:
        source = await self._resolve_list(source_list)
        destination = await self._resolve_list(destination_list)
        if source["id"] == destination["id"]:
            raise GroceriesError("Source and destination grocery lists must be different.")
        grocery_item = await self._resolve_item(source, item)
        if not confirm:
            return {
                "action": "move",
                "source_list": source["name"],
                "destination_list": destination["name"],
                "item": grocery_item["name"],
                "confirmed": False,
                "requires_confirmation": True,
            }

        await self._call(
            "add_item_to_list",
            str(destination["id"]),
            str(grocery_item["name"]),
            auto_category=True,
            note=grocery_item.get("note"),
        )
        try:
            await self._call(
                "remove_item_from_list",
                str(source["id"]),
                str(grocery_item["id"]),
            )
        except GroceriesError:
            raise GroceriesError(
                "Item was added to the destination, but could not be removed from the source."
            ) from None
        return {
            "action": "move",
            "source_list": source["name"],
            "destination_list": destination["name"],
            "item": grocery_item["name"],
            "confirmed": True,
        }


__all__ = ["GroceriesClient", "GroceriesError", "PyOurGroceriesClient"]
