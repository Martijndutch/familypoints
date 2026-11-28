"""FamilyPoints sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import TASK_PENDING
from .coordinator import FamilyPointsCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[FamilyPointsCoordinator],
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up member point sensors and the approval aggregate."""
    coordinator = entry.runtime_data
    entities: list[FamilyPointsBaseSensor] = [
        FamilyPointsMemberSensor(coordinator, member_id)
        for member_id, member in coordinator.model.members.items()
        if member.actief
    ]
    entities.append(FamilyPointsPendingSensor(coordinator))
    async_add_entities(entities)


class FamilyPointsBaseSensor(CoordinatorEntity[FamilyPointsCoordinator], SensorEntity):
    """Common FamilyPoints sensor behavior."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset(
        {"familypoints_data", "coordinator_data", "data", "taken"}
    )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the complete coordinator snapshot for the custom card."""
        return {
            "familypoints_data": self.coordinator.snapshot,
            "coordinator_data": self.coordinator.snapshot,
            "data": self.coordinator.snapshot,
        }


class FamilyPointsMemberSensor(FamilyPointsBaseSensor):
    """Point balance and complete model data for one member."""

    _attr_icon = "mdi:star-circle"
    _attr_native_unit_of_measurement = "ptn"

    def __init__(self, coordinator: FamilyPointsCoordinator, member_id: str) -> None:
        super().__init__(coordinator)
        self.member_id = member_id
        self._attr_unique_id = f"familypoints_{member_id}_points"
        self._attr_translation_key = "points"

    @property
    def member(self) -> Any:
        """Return the current member, falling back to unavailable defaults."""
        return self.coordinator.model.members.get(self.member_id)

    @property
    def name(self) -> str | None:
        """Use the configured Dutch display name."""
        return f"{self.member.weergavenaam} punten" if self.member else None

    @property
    def available(self) -> bool:
        """Only active configured members are available."""
        return super().available and self.member is not None and self.member.actief

    @property
    def native_value(self) -> int | None:
        """Return spendable points."""
        return self.member.punten_saldo if self.member else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return member fields plus the full frontend snapshot."""
        attrs = super().extra_state_attributes
        member = self.member
        if member is None:
            return attrs
        open_tasks = sum(
            task.status == "open" and member.ha_user_id in task.toegewezen_user_ids
            for task in self.coordinator.model.task_instances.values()
        )
        pending = sum(
            task.status == TASK_PENDING
            and member.ha_user_id == task.uitgevoerd_door_user_id
            for task in self.coordinator.model.task_instances.values()
        )
        reward = self.coordinator.model.rewards.get(member.actieve_beloning_id or "")
        progress = (
            min(100.0, member.punten_saldo * 100 / reward.kosten)
            if reward and reward.kosten
            else 0.0
        )
        return {
            **attrs,
            **member.to_dict(),
            "open_taken_aantal": open_tasks,
            "wachtend_aantal": pending,
            "actieve_beloning_titel": reward.titel if reward else None,
            "actieve_beloning_kosten": reward.kosten if reward else None,
            "spaardoel_percentage": round(progress, 2),
        }


class FamilyPointsPendingSensor(FamilyPointsBaseSensor):
    """Pending approvals aggregate and compact queue."""

    _attr_icon = "mdi:clipboard-check-outline"
    _attr_translation_key = "pending_approvals"
    _attr_unique_id = "familypoints_pending_approvals"

    @property
    def name(self) -> str:
        return "Openstaande goedkeuringen"

    @property
    def native_value(self) -> int:
        """Count tasks waiting for approval."""
        return sum(
            task.status == TASK_PENDING
            for task in self.coordinator.model.task_instances.values()
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return compact pending tasks and a full snapshot."""
        return {
            **super().extra_state_attributes,
            "taken": [
                {
                    "instance_id": task.instance_id,
                    "titel": task.titel,
                    "punten": task.punten,
                    "uitgevoerd_door_user_id": task.uitgevoerd_door_user_id,
                    "foto_url": task.foto_url,
                    "ai_oordeel": (
                        task.ai_oordeel.to_dict() if task.ai_oordeel else None
                    ),
                }
                for task in self.coordinator.model.task_instances.values()
                if task.status == TASK_PENDING
            ],
        }
