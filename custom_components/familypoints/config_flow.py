"""Config flow for FamilyPoints."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    AI_DECISION_MODES,
    AI_MODE_OFF,
    AI_MODES,
    DEFAULT_ACCENT_COLOR,
    DEFAULT_AI_CONFIDENCE,
    DEFAULT_AI_DECISION_MODE,
    DEFAULT_AI_MODE,
    DEFAULT_AVATAR_ICON,
    DEFAULT_REMINDER_TIME,
    DEFAULT_WEEK_SUMMARY_TIME,
    DOMAIN,
    ROLE_CHILD,
    ROLE_PARENT,
    ROLES,
)

CONF_MEMBERS = "members"
CONF_AI_MODE = "ai_mode"
CONF_AI_DECISION_MODE = "ai_decision_mode"
CONF_AI_URL = "ai_url"
CONF_AI_MODEL = "ai_model"
CONF_AI_AGENT = "ai_agent"
CONF_AI_CONFIDENCE = "ai_confidence"
CONF_REMINDER_TIME = "reminder_time"
CONF_WEEK_SUMMARY_TIME = "week_summary_time"



def _member_key(user_id: str, field: str) -> str:
    """Build a config-flow-safe key for a member field."""
    return f"member_{user_id}_{field}"


def _member_options(
    raw: Mapping[str, Any], current: Mapping[str, Any], user_id: str
) -> dict[str, Any]:
    """Extract one submitted member, while ignoring unknown fields."""
    if not bool(raw.get(_member_key(user_id, "enabled"))):
        return {}
    selected_notify = raw.get(_member_key(user_id, "notify_services"), [])
    if isinstance(selected_notify, str):
        selected_notify = [selected_notify]
    old = current.get(user_id, {})
    return {
        "ha_user_id": user_id,
        "weergavenaam": str(raw.get(_member_key(user_id, "weergavenaam")) or user_id),
        "rol": raw.get(_member_key(user_id, "rol"), old.get("rol", ROLE_CHILD)),
        "actief": True,
        "accentkleur": str(
            raw.get(
                _member_key(user_id, "accentkleur"),
                old.get("accentkleur", DEFAULT_ACCENT_COLOR),
            )
        ),
        "avatar_icoon": old.get("avatar_icoon", DEFAULT_AVATAR_ICON),
        "notify_services": list(dict.fromkeys(map(str, selected_notify or []))),
    }


async def _async_users(hass: Any) -> list[Any]:
    """Return active, non-system Home Assistant users."""
    return sorted(
        (
            user
            for user in await hass.auth.async_get_users()
            if user.is_active and not user.system_generated
        ),
        key=lambda user: (user.name or user.id).casefold(),
    )


def _default_settings(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return normalized settings with compatibility aliases."""
    return {
        CONF_AI_MODE: data.get(
            CONF_AI_MODE, data.get("ai_judge_mode", DEFAULT_AI_MODE)
        ),
        CONF_AI_DECISION_MODE: data.get(
            CONF_AI_DECISION_MODE,
            data.get("ai_beoordelingsmodus", DEFAULT_AI_DECISION_MODE),
        ),
        CONF_AI_URL: data.get(
            CONF_AI_URL, data.get("ollama_url", "http://127.0.0.1:11434")
        ),
        CONF_AI_MODEL: data.get(
            CONF_AI_MODEL, data.get("ollama_model", "llama3.2-vision")
        ),
        CONF_AI_AGENT: data.get(
            CONF_AI_AGENT,
            data.get(
                "conversation_agent",
                data.get(
                    "conversation_agent_id",
                    data.get(
                        "ai_agent_id",
                        "conversation.home_assistant",
                    ),
                ),
            ),
        ),
        CONF_AI_CONFIDENCE: data.get(
            CONF_AI_CONFIDENCE,
            data.get("ai_confidence_threshold", DEFAULT_AI_CONFIDENCE),
        ),
        CONF_REMINDER_TIME: data.get(
            CONF_REMINDER_TIME, data.get("reminder_tijd", DEFAULT_REMINDER_TIME)
        ),
        CONF_WEEK_SUMMARY_TIME: data.get(
            CONF_WEEK_SUMMARY_TIME,
            data.get("week_summary_tijd", DEFAULT_WEEK_SUMMARY_TIME),
        ),
    }


def _compatibility_settings(data: Mapping[str, Any]) -> dict[str, Any]:
    """Add aliases consumed by independently owned action modules."""
    settings = dict(data)
    settings.update(
        {
            "ollama_url": settings.get(
                CONF_AI_URL, "http://127.0.0.1:11434"
            ),
            "ollama_model": settings.get(CONF_AI_MODEL, "llama3.2-vision"),
            "conversation_agent_id": settings.get(CONF_AI_AGENT, ""),
            "conversation_agent": settings.get(CONF_AI_AGENT, ""),
            "ai_agent_id": settings.get(CONF_AI_AGENT, ""),
            "ai_task_entity_id": (
                settings.get(CONF_AI_AGENT, "")
                if str(settings.get(CONF_AI_AGENT, "")).startswith("ai_task.")
                else ""
            ),
            "ai_confidence_threshold": settings.get(
                CONF_AI_CONFIDENCE, DEFAULT_AI_CONFIDENCE
            ),
            "reminder_tijd": settings.get(CONF_REMINDER_TIME, DEFAULT_REMINDER_TIME),
            "week_summary_tijd": settings.get(
                CONF_WEEK_SUMMARY_TIME, DEFAULT_WEEK_SUMMARY_TIME
            ),
        }
    )
    return settings


class FamilyPointsConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a FamilyPoints config flow."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        self._members: dict[str, dict[str, Any]] = {}
        self._old_data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Start with HA user/member configuration."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return await self._async_member_step(user_input)

    async def _async_member_step(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        users = await _async_users(self.hass)
        current = self._members or self._old_data.get(CONF_MEMBERS, {})
        if user_input is not None:
            self._members = {
                user.id: member
                for user in users
                if (member := _member_options(user_input, current, user.id))
            }
            if not self._members:
                return self.async_show_form(
                    step_id="members",
                    data_schema=self._members_schema(users, current),
                    errors={"base": "no_members"},
                )
            return await self.async_step_notifications()

        return self.async_show_form(
            step_id="members",
            data_schema=self._members_schema(users, current),
        )

    def _members_schema(
        self, users: list[Any], current: Mapping[str, Any]
    ) -> vol.Schema:
        notify_options = sorted(
            f"notify.{name}"
            for name in self.hass.services.async_services().get("notify", {})
            if name.startswith("mobile_app_")
        )
        schema: dict[Any, Any] = {}
        for user in users:
            old = current.get(user.id, {})
            selected = bool(old) or user.is_owner
            schema[
                vol.Optional(
                    _member_key(user.id, "enabled"),
                    default=selected,
                    description={"suggested_value": selected},
                )
            ] = selector.BooleanSelector()
            schema[
                vol.Optional(
                    _member_key(user.id, "weergavenaam"),
                    default=old.get("weergavenaam") or user.name or user.id,
                    description={
                        "suggested_value": (
                            old.get("weergavenaam") or user.name or user.id
                        )
                    },
                )
            ] = selector.TextSelector()
            schema[
                vol.Optional(
                    _member_key(user.id, "rol"),
                    default=old.get(
                        "rol", ROLE_PARENT if user.is_admin else ROLE_CHILD
                    ),
                )
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(ROLES), mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
            schema[
                vol.Optional(
                    _member_key(user.id, "accentkleur"),
                    default=old.get("accentkleur", DEFAULT_ACCENT_COLOR),
                )
            ] = selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.COLOR)
            )
            schema[
                vol.Optional(
                    _member_key(user.id, "notify_services"),
                    default=list(old.get("notify_services", [])),
                )
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=notify_options,
                    multiple=True,
                    custom_value=True,
                )
            )
        return vol.Schema(schema)

    async def async_step_members(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle member step (also used by flows resumed at this step)."""
        return await self._async_member_step(user_input)

    async def async_step_notifications(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Configure AI and reminder behavior."""
        defaults = _default_settings(self._old_data)
        if user_input is not None:
            data = _compatibility_settings(
                {CONF_MEMBERS: self._members, **defaults, **user_input}
            )
            return self.async_create_entry(title="FamilyPoints", data=data)
        return self.async_show_form(
            step_id="notifications",
            data_schema=self._notifications_schema(defaults),
        )

    @staticmethod
    def _notifications_schema(defaults: Mapping[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(
                    CONF_AI_MODE, default=defaults[CONF_AI_MODE]
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=list(AI_MODES))
                ),
                vol.Required(
                    CONF_AI_DECISION_MODE,
                    default=defaults[CONF_AI_DECISION_MODE],
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=list(AI_DECISION_MODES))
                ),
                vol.Optional(
                    CONF_AI_URL, default=defaults[CONF_AI_URL]
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_AI_MODEL, default=defaults[CONF_AI_MODEL]
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_AI_AGENT, default=defaults[CONF_AI_AGENT]
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["conversation", "ai_task"])
                ),
                vol.Optional(
                    CONF_AI_CONFIDENCE,
                    default=defaults[CONF_AI_CONFIDENCE],
                ): vol.All(vol.Coerce(float), vol.Range(min=0, max=1)),
                vol.Optional(
                    CONF_REMINDER_TIME,
                    default=defaults[CONF_REMINDER_TIME],
                ): selector.TimeSelector(),
                vol.Optional(
                    CONF_WEEK_SUMMARY_TIME,
                    default=defaults[CONF_WEEK_SUMMARY_TIME],
                ): selector.TimeSelector(),
            }
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> FamilyPointsOptionsFlow:
        """Return the options flow."""
        return FamilyPointsOptionsFlow(config_entry)


class FamilyPointsOptionsFlow(config_entries.OptionsFlow):
    """Edit member and integration settings."""

    def __init__(self, entry: config_entries.ConfigEntry) -> None:
        self.entry = entry
        self._data = deepcopy(dict(entry.options or entry.data))
        self._members = deepcopy(self._data.get(CONF_MEMBERS, {}))

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Open the same member editor as initial setup."""
        return await self.async_step_members(user_input)

    async def async_step_members(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Edit the participating members."""
        users = await _async_users(self.hass)
        schema = FamilyPointsConfigFlow._members_schema(self, users, self._members)
        if user_input is not None:
            self._members = {
                user.id: member
                for user in users
                if (member := _member_options(user_input, self._members, user.id))
            }
            if not self._members:
                return self.async_show_form(
                    step_id="members",
                    data_schema=schema,
                    errors={"base": "no_members"},
                )
            return await self.async_step_notifications()
        return self.async_show_form(step_id="members", data_schema=schema)

    async def async_step_notifications(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Edit AI and reminder settings."""
        defaults = _default_settings(self._data)
        if user_input is not None:
            self._data.update(user_input)
            self._data[CONF_MEMBERS] = self._members
            return self.async_create_entry(
                title="", data=_compatibility_settings(self._data)
            )
        return self.async_show_form(
            step_id="notifications",
            data_schema=FamilyPointsConfigFlow._notifications_schema(defaults),
        )

