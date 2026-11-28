"""Persistente opslag voor FamilyPoints."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_MINOR_VERSION, STORAGE_VERSION
from .models import FamilyPointsData


class FamilyPointsStore:
    """Schemabeheer rond Home Assistants `.storage/familypoints`."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            STORAGE_KEY,
            minor_version=STORAGE_MINOR_VERSION,
            migrate_func=self._async_migrate,
        )

    async def _async_migrate(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Normaliseer gegevens van eerdere opslagversies."""
        del old_minor_version
        return FamilyPointsData.migrate(old_data, old_major_version)

    async def async_load(self) -> FamilyPointsData:
        """Laad de opslag; retourneer een lege, geldige toestand indien afwezig."""
        stored = await self._store.async_load()
        if stored is None:
            return FamilyPointsData.defaults()
        return FamilyPointsData.from_dict(stored)

    async def async_save(self, data: FamilyPointsData) -> None:
        """Schrijf een volledig gevalideerde momentopname atomair weg."""
        await self._store.async_save(data.to_dict())

