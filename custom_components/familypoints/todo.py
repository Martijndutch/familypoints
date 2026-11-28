"""FamilyPoints gedeelde boodschappenlijst."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import uuid4

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.storage import Store

from .const import DOMAIN

STORAGE_KEY = f"{DOMAIN}.shopping"
STORAGE_VERSION = 1


class FamilyPointsTodoList(TodoListEntity):
    """Boodschappenlijst die door alle gezinsleden wordt gedeeld."""

    _attr_name = "Boodschappen"
    _attr_unique_id = f"{DOMAIN}_shopping"
    _attr_has_entity_name = True
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.MOVE_TODO_ITEM
    )

    def __init__(self, coordinator: Any, store: Store[dict[str, Any]]) -> None:
        self.coordinator = coordinator
        self._store = store
        self._items: list[TodoItem] = []

    @property
    def todo_items(self) -> list[TodoItem]:
        """Geef een kopie terug om ongecontroleerde mutatie te voorkomen."""
        return list(self._items)

    async def async_added_to_hass(self) -> None:
        """Laad opgeslagen items wanneer de entiteit wordt toegevoegd."""
        await super().async_added_to_hass()
        stored = await self._store.async_load()
        raw_items = stored.get("items", []) if isinstance(stored, dict) else []
        self._items = [
            TodoItem(
                uid=str(item["uid"]),
                summary=str(item.get("summary", "")),
                status=TodoItemStatus(item.get("status", TodoItemStatus.NEEDS_ACTION)),
                due=_parse_due(item.get("due")),
                description=item.get("description"),
            )
            for item in raw_items
            if isinstance(item, dict) and item.get("uid") and item.get("summary")
        ]

    async def _async_save(self) -> None:
        await self._store.async_save(
            {
                "items": [
                    {
                        "uid": item.uid,
                        "summary": item.summary,
                        "status": item.status,
                        "due": item.due.isoformat() if item.due else None,
                        "description": item.description,
                    }
                    for item in self._items
                ]
            }
        )
        self.async_write_ha_state()

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Voeg een item toe."""
        summary = (item.summary or "").strip()
        if not summary:
            raise ValueError("Een boodschap moet een naam hebben")
        self._items.append(
            TodoItem(
                uid=uuid4().hex,
                summary=summary,
                status=item.status or TodoItemStatus.NEEDS_ACTION,
                due=item.due,
                description=item.description,
            )
        )
        await self._async_save()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Werk een item bij op UID."""
        index = self._index(item.uid)
        current = self._items[index]
        self._items[index] = TodoItem(
            uid=current.uid,
            summary=item.summary if item.summary is not None else current.summary,
            status=item.status if item.status is not None else current.status,
            due=item.due if item.due is not None else current.due,
            description=(
                item.description
                if item.description is not None
                else current.description
            ),
        )
        await self._async_save()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Verwijder de opgegeven items."""
        wanted = set(uids)
        self._items = [item for item in self._items if item.uid not in wanted]
        await self._async_save()

    async def async_move_todo_item(
        self, uid: str, previous_uid: str | None = None
    ) -> None:
        """Verplaats een item achter previous_uid, of naar boven."""
        index = self._index(uid)
        item = self._items.pop(index)
        if previous_uid is None:
            self._items.insert(0, item)
        else:
            previous_index = self._index(previous_uid)
            self._items.insert(previous_index + 1, item)
        await self._async_save()

    def _index(self, uid: str | None) -> int:
        for index, item in enumerate(self._items):
            if item.uid == uid:
                return index
        raise ValueError(f"Onbekend boodschappenitem: {uid}")


def _parse_due(value: Any) -> date | datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Stel de ene gedeelde boodschappenentiteit in."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entity = FamilyPointsTodoList(
        coordinator, Store(hass, STORAGE_VERSION, STORAGE_KEY)
    )
    async_add_entities([entity])
