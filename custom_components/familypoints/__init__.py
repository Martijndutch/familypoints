"""The FamilyPoints integration."""

from __future__ import annotations

from importlib import import_module
import inspect
import logging
from pathlib import Path
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import DOMAIN
from .coordinator import FamilyPointsCoordinator
from .models import FamilyPointsData

_LOGGER = logging.getLogger(__name__)

PLATFORMS: Final = (Platform.SENSOR, Platform.TODO)
CARD_URL: Final = f"/{DOMAIN}/familypoints-card.js"
_CARD_FILE = Path(__file__).parent / "www" / "familypoints-card.js"
_SETUP_KEY: Final = f"{DOMAIN}_frontend_setup"

FamilyPointsConfigEntry = ConfigEntry[FamilyPointsCoordinator]


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up domain-wide resources once."""
    del config
    await _async_setup_frontend(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: FamilyPointsConfigEntry
) -> bool:
    """Set up one FamilyPoints config entry."""
    if not entry.options:
        hass.config_entries.async_update_entry(entry, options=dict(entry.data))
    coordinator = FamilyPointsCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception as err:
        raise ConfigEntryNotReady("FamilyPoints kon de opslag niet laden") from err
    entry.runtime_data = coordinator
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await _async_setup_frontend(hass)
    await _async_setup_optional_actions(hass, coordinator, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    entry.async_on_unload(coordinator.async_shutdown_actions)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: FamilyPointsConfigEntry
) -> bool:
    """Unload FamilyPoints and its platforms."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return True


async def _async_update_listener(
    hass: HomeAssistant, entry: FamilyPointsConfigEntry
) -> None:
    """Apply options without requiring a full Home Assistant restart."""
    del hass
    await entry.runtime_data.async_config_changed()


async def async_migrate_entry(
    hass: HomeAssistant, entry: ConfigEntry
) -> bool:
    """Migrate old config-entry shapes without discarding unknown options."""
    if entry.version > 1:
        _LOGGER.error(
            "Cannot migrate FamilyPoints config entry from version %s",
            entry.version,
        )
        return False
    data = dict(entry.data)
    options = dict(entry.options)
    changed = entry.version < 1 or entry.minor_version < 1

    def migrate_container(container: dict[str, Any]) -> dict[str, Any]:
        result = dict(container)
        members = result.get("members", result.get("gezinsleden"))
        if isinstance(members, list):
            result["members"] = {
                item["ha_user_id"]: item
                for item in members
                if isinstance(item, dict) and item.get("ha_user_id")
            }
        elif isinstance(members, dict):
            result["members"] = members
        aliases = {
            "ai_judge_mode": "ai_mode",
            "ai_beoordelingsmodus": "ai_decision_mode",
            "ollama_url": "ai_url",
            "ollama_model": "ai_model",
            "conversation_agent": "ai_agent",
            "conversation_agent_id": "ai_agent",
            "ai_agent_id": "ai_agent",
            "ai_task_entity_id": "ai_agent",
            "ai_confidence_threshold": "ai_confidence",
            "reminder_tijd": "reminder_time",
            "week_summary_tijd": "week_summary_time",
        }
        for old, new in aliases.items():
            if old in result and new not in result:
                result[new] = result[old]
        return result

    new_data = migrate_container(data)
    new_options = migrate_container(options)
    if new_data != data or new_options != options:
        changed = True
    if changed:
        hass.config_entries.async_update_entry(
            entry, data=new_data, options=new_options, version=1, minor_version=1
        )
    return True


async def _async_setup_frontend(hass: HomeAssistant) -> None:
    """Register the static card and Lovelace module resource idempotently."""
    marker = hass.data.setdefault(_SETUP_KEY, {"static": False, "resource": False})
    if not marker["static"]:
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(_CARD_FILE), cache_headers=True)]
        )
        marker["static"] = True

    if marker["resource"]:
        return
    try:
        from homeassistant.components.lovelace import LOVELACE_DATA, MODE_STORAGE

        lovelace = hass.data.get(LOVELACE_DATA)
        if lovelace is None or lovelace.resource_mode != MODE_STORAGE:
            marker["resource"] = True
            return
        collection = lovelace.resources
        await collection.async_get_info()
        if not any(item.get("url") == CARD_URL for item in collection.async_items()):
            await collection.async_create_item({"url": CARD_URL, "res_type": "module"})
        marker["resource"] = True
    except Exception:  # A YAML Lovelace configuration is a supported fallback.
        _LOGGER.exception("Kon de FamilyPoints Lovelace-resource niet registreren")


async def _async_setup_optional_actions(
    hass: HomeAssistant,
    coordinator: FamilyPointsCoordinator,
    entry: FamilyPointsConfigEntry,
) -> None:
    """Load action-owned modules only when present."""
    setups = {
        "services": ("async_setup_services", "register_service_handlers"),
        "notifications": ("async_setup_services", "async_setup_notifications"),
        "upload": ("async_setup_upload_endpoint", "async_setup_upload"),
    }
    services_registered = False
    for module_name, function_names in setups.items():
        if module_name == "notifications" and services_registered:
            continue
        try:
            module = import_module(f"{__package__}.{module_name}")
            setup = next(
                (
                    getattr(module, function_name)
                    for function_name in function_names
                    if callable(getattr(module, function_name, None))
                ),
                None,
            )
            if setup is None:
                continue
            result = setup(hass, coordinator)
            if inspect.isawaitable(result):
                result = await result
            # Calls are normally implemented as regular synchronous hooks that
            # register an async callback for config entry unload.
            coordinator.add_action_unsub(result if callable(result) else None)
            if module_name in {"services", "notifications"}:
                services_registered = True
        except ModuleNotFoundError as err:
            if err.name != f"{__package__}.{module_name}":
                raise
        except Exception:
            _LOGGER.exception(
                "FamilyPoints optionele module %s faalde bij setup", module_name
            )

