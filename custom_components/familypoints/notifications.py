"""FamilyPoints-services en Companion App-meldingen."""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Iterable
from datetime import timedelta
from typing import Any

import voluptuous as vol
from homeassistant.core import Event, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import (
    ASSIGNMENT_MODES,
    DOMAIN,
    EXPIRY_POLICIES,
    REPEAT_TYPES,
    ROLE_CHILD,
    ROLE_PARENT,
    TASK_APPROVED,
    TASK_OPEN,
    WEEKDAYS,
)
from .upload import async_setup_upload_endpoint
from .picnic import async_setup_picnic_endpoint

_LOGGER = logging.getLogger(__name__)

SERVICE_TASK_REPORT = "taak_afmelden"
SERVICE_TASK_APPROVE = "taak_goedkeuren"
SERVICE_TASK_REJECT = "taak_afkeuren"
SERVICE_TASK_REACTIVATE = "taak_opnieuw_activeren"
ACTION_EVENT = "mobile_app_notification_action"
ACTION_PATTERN = re.compile(r"^FP_(APPROVE|REJECT|FULFILL):([A-Za-z0-9_-]{1,128})$")
NOTIFY_SERVICE = re.compile(r"^[a-z0-9_]+$")

REPEAT_SCHEMA = vol.Schema(
    {
        vol.Required("type"): vol.In(REPEAT_TYPES),
        vol.Optional("tijd"): vol.Any(None, cv.time),
        vol.Optional("dagen", default=[]): [vol.In(WEEKDAYS)],
        vol.Optional("interval_dagen"): vol.All(vol.Coerce(int), vol.Range(min=1)),
        vol.Optional("verloop_beleid", default="blijft_staan"): vol.In(
            EXPIRY_POLICIES
        ),
    }
)

SCHEMAS = {
    SERVICE_TASK_REPORT: vol.Schema(
        {
            vol.Required("instance_id"): cv.string,
            vol.Optional("foto_url"): cv.string,
        }
    ),
    SERVICE_TASK_APPROVE: vol.Schema({vol.Required("instance_id"): cv.string}),
    SERVICE_TASK_REJECT: vol.Schema(
        {
            vol.Required("instance_id"): cv.string,
            vol.Optional("reden", default=""): cv.string,
        }
    ),
    SERVICE_TASK_REACTIVATE: vol.Schema({vol.Required("instance_id"): cv.string}),
    "punten_aanpassen": vol.Schema(
        {
            vol.Required("ha_user_id"): cv.string,
            vol.Required("punten"): vol.All(
                vol.Coerce(int), vol.Range(min=-100000, max=100000)
            ),
            vol.Required("reden"): vol.All(cv.string, vol.Length(min=1)),
        }
    ),
    "spaardoel_kiezen": vol.Schema({vol.Required("reward_id"): cv.string}),
    "beloning_inwisselen": vol.Schema({vol.Required("reward_id"): cv.string}),
    "beloning_uitkeren": vol.Schema({vol.Required("claim_id"): cv.string}),
    "taak_sjabloon_opslaan": vol.Schema(
        {
            vol.Optional("template_id"): cv.string,
            vol.Required("titel"): vol.All(cv.string, vol.Length(min=1)),
            vol.Optional("beschrijving", default=""): cv.string,
            vol.Optional("icoon", default=""): cv.string,
            vol.Required("punten"): vol.All(vol.Coerce(int), vol.Range(min=0)),
            vol.Required("toewijzingsmodus"): vol.In(ASSIGNMENT_MODES),
            vol.Optional("toegewezen_user_ids", default=[]): vol.All(
                cv.ensure_list, [cv.string]
            ),
            vol.Optional("goedkeuring_vereist", default=True): cv.boolean,
            vol.Optional("foto_verplicht", default=False): cv.boolean,
            vol.Optional("ai_beoordeling_actief", default=False): cv.boolean,
            vol.Optional("ai_criteria", default=""): cv.string,
            vol.Optional("direct_aanmaken", default=False): cv.boolean,
            vol.Optional("herhaling"): REPEAT_SCHEMA,
        }
    ),
    "taak_sjabloon_verwijderen": vol.Schema(
        {vol.Required("template_id"): cv.string}
    ),
    "taak_verwijderen": vol.Schema({vol.Required("instance_id"): cv.string}),
    "beloning_opslaan": vol.Schema(
        {
            vol.Optional("reward_id"): cv.string,
            vol.Required("titel"): vol.All(cv.string, vol.Length(min=1)),
            vol.Optional("beschrijving", default=""): cv.string,
            vol.Optional("icoon", default=""): cv.string,
            vol.Required("kosten"): vol.All(vol.Coerce(int), vol.Range(min=0)),
            vol.Optional("zichtbaar_voor_user_ids", default=["all"]): vol.All(
                cv.ensure_list, [cv.string], vol.Length(min=1)
            ),
        }
    ),
    "beloning_verwijderen": vol.Schema({vol.Required("reward_id"): cv.string}),
}


class FamilyPointsServices:
    """Registreer handlers en vertaal acties veilig naar coordinator-calls."""

    def __init__(self, hass: HomeAssistant, coordinator: Any) -> None:
        self.hass = hass
        self.coordinator = coordinator

    def member_id(self, user_id: str | None) -> Any:
        if not user_id:
            raise Unauthorized(
                "Een FamilyPoints-actie vereist een Home Assistant-gebruiker"
            )
        member = self.coordinator.data.members.get(user_id)
        if member is None or not member.actief:
            raise Unauthorized("Je bent geen actief FamilyPoints-gezinslid")
        return member

    def require_parent(self, user_id: str | None) -> Any:
        member = self.member_id(user_id)
        if member.rol != ROLE_PARENT:
            raise Unauthorized("Alleen een ouder mag deze actie uitvoeren")
        return member

    async def _method(
        self, name: str, /, *args: Any, **kwargs: Any
    ) -> Any:
        method = getattr(self.coordinator, name, None)
        if method is None:
            raise HomeAssistantError(f"Coordinator ondersteunt {name} niet")
        result = method(*args, **kwargs)
        if inspect.isawaitable(result):
            result = await result
        return result

    async def handle(self, service: str, call: ServiceCall) -> None:
        user_id = call.context.user_id
        data = dict(call.data)
        if service == SERVICE_TASK_REPORT:
            self.member_id(user_id)
            await self._method(
                "async_report_task",
                data["instance_id"],
                user_id,
                data.get("foto_url"),
            )
        elif service == SERVICE_TASK_APPROVE:
            self.require_parent(user_id)
            await self._method("async_approve_task", data["instance_id"], user_id)
        elif service == SERVICE_TASK_REJECT:
            self.require_parent(user_id)
            await self._method(
                "async_reject_task", data["instance_id"], user_id, data["reden"]
            )
        elif service == SERVICE_TASK_REACTIVATE:
            self.require_parent(user_id)
            await self._method("async_reactivate_task", data["instance_id"], user_id)
        elif service == "punten_aanpassen":
            self.require_parent(user_id)
            await self._method(
                "async_adjust_points",
                data["ha_user_id"],
                data["punten"],
                data["reden"],
                user_id,
            )
        elif service == "spaardoel_kiezen":
            self.member_id(user_id)
            await self._method("async_select_goal", data["reward_id"], user_id)
        elif service == "beloning_inwisselen":
            self.member_id(user_id)
            await self._method("async_claim_reward", data["reward_id"], user_id)
        elif service == "beloning_uitkeren":
            self.require_parent(user_id)
            await self._method("async_fulfill_reward", data["claim_id"], user_id)
        elif service == "taak_sjabloon_opslaan":
            self.require_parent(user_id)
            await self._method(
                "async_save_task_template",
                data.get("template_id"),
                user_id,
                data,
            )
        elif service == "taak_sjabloon_verwijderen":
            self.require_parent(user_id)
            await self._method(
                "async_delete_task_template", data["template_id"], user_id
            )
        elif service == "taak_verwijderen":
            self.require_parent(user_id)
            await self._method(
                "async_delete_task_instance", data["instance_id"], user_id
            )
        elif service == "beloning_opslaan":
            self.require_parent(user_id)
            await self._method(
                "async_save_reward", data.get("reward_id"), user_id, data
            )
        elif service == "beloning_verwijderen":
            self.require_parent(user_id)
            await self._method(
                "async_delete_reward", data["reward_id"], user_id
            )
        else:
            raise HomeAssistantError("Onbekende FamilyPoints-service")

    async def async_action(self, event: Event) -> None:
        """Verwerk uitsluitend acties van een geauthenticeerde ouder."""
        action = str(event.data.get("action", ""))
        match = ACTION_PATTERN.fullmatch(action)
        if match is None:
            return
        operation, resource_id = match.groups()
        user_id = event.context.user_id
        try:
            self.require_parent(user_id)
            if operation == "APPROVE":
                await self._method("async_approve_task", resource_id, user_id)
            elif operation == "REJECT":
                await self._method("async_reject_task", resource_id, user_id, "")
            else:
                await self._method("async_fulfill_reward", resource_id, user_id)
        except (Unauthorized, HomeAssistantError):
            return

    async def async_notify(
        self,
        services: list[str],
        title: str,
        message: str,
        *,
        actions: list[dict[str, str]] | None = None,
        image: str | None = None,
        tag: str | None = None,
    ) -> None:
        """Stuur één melding naar iedere geldige geregistreerde dienst."""
        payload: dict[str, Any] = {"title": title, "message": message, "data": {}}
        if actions:
            payload["data"]["actions"] = actions
        if image:
            payload["data"]["image"] = image
        if tag:
            payload["data"]["tag"] = tag
        unique = list(dict.fromkeys(services))
        for configured in unique:
            service = configured.removeprefix("notify.")
            if not NOTIFY_SERVICE.fullmatch(service):
                continue
            if not self.hass.services.has_service("notify", service):
                continue
            try:
                await self.hass.services.async_call(
                    "notify", service, payload, blocking=True
                )
            except Exception:
                _LOGGER.exception(
                    "Kon FamilyPoints-melding niet verzenden via notify.%s",
                    service,
                )


def actionable_id(operation: str, resource_id: str) -> str:
    """Maak een stabiele mobiele actie-ID."""
    if operation not in {"APPROVE", "REJECT", "FULFILL"}:
        raise ValueError("Ongeldige notificatieactie")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", resource_id):
        raise ValueError("Ongeldige resource-ID")
    return f"FP_{operation}:{resource_id}"


async def async_setup_services(hass: HomeAssistant, coordinator: Any) -> Any:
    """Registreer alle services, mobiele acties en de upload-endpoint."""
    handlers = FamilyPointsServices(hass, coordinator)
    for service, schema in SCHEMAS.items():
        if hass.services.has_service(DOMAIN, service):
            hass.services.async_remove(DOMAIN, service)

        async def handler(
            call: ServiceCall,
            registered_service: str = service,
        ) -> None:
            await handlers.handle(registered_service, call)

        hass.services.async_register(
            DOMAIN, service, handler, schema=schema
        )
    coordinator.familypoints_notifications = handlers
    await async_setup_upload_endpoint(hass, coordinator)
    await async_setup_picnic_endpoint(hass, coordinator)
    return hass.bus.async_listen(ACTION_EVENT, handlers.async_action)


async def register_service_handlers(
    hass: HomeAssistant, coordinator: Any
) -> Any:
    """Compatibele, expliciete naam voor setup vanuit de core-coordinator."""
    return await async_setup_services(hass, coordinator)


def _handlers(coordinator: Any) -> FamilyPointsServices:
    """Return the configured notification handlers, or a functional fallback."""
    handlers = getattr(coordinator, "familypoints_notifications", None)
    if isinstance(handlers, FamilyPointsServices):
        return handlers
    return FamilyPointsServices(coordinator.hass, coordinator)


def _member_services(coordinator: Any, member_ids: Iterable[str]) -> list[str]:
    """Collect all configured notification services for the requested members."""
    services: list[str] = []
    for member_id in member_ids:
        member = coordinator.data.members.get(member_id)
        if member and member.actief:
            services.extend(member.notify_services)
    return list(dict.fromkeys(services))


def _parents(coordinator: Any) -> list[str]:
    return [
        member.ha_user_id
        for member in coordinator.data.members.values()
        if member.actief and member.rol == ROLE_PARENT
    ]


async def async_notify_task_submitted(coordinator: Any, instance_id: str) -> None:
    """Notify every configured parent and expose approval actions."""
    task = coordinator.data.task_instances[instance_id]
    actor = coordinator.data.members.get(task.uitgevoerd_door_user_id)
    actor_name = actor.weergavenaam if actor else "Een gezinslid"
    message = (
        f"{actor_name} heeft '{task.titel}' (+{task.punten} ptn) afgemeld."
    )
    if task.ai_oordeel:
        message += (
            f" AI-oordeel: {task.ai_oordeel.status} "
            f"({round(task.ai_oordeel.zekerheid * 100)}%): "
            f"{task.ai_oordeel.toelichting}"
        )
    await _handlers(coordinator).async_notify(
        _member_services(coordinator, _parents(coordinator)),
        f"Taak klaar: {actor_name}",
        message,
        actions=[
            {"action": actionable_id("APPROVE", instance_id), "title": "Goedkeuren"},
            {"action": actionable_id("REJECT", instance_id), "title": "Afwijzen"},
        ],
        image=task.foto_url,
        tag=f"familypoints_task_{instance_id}",
    )


async def async_notify_task_approved(coordinator: Any, instance_id: str) -> None:
    """Notify the member whose task was approved."""
    task = coordinator.data.task_instances[instance_id]
    member_id = task.uitgevoerd_door_user_id
    if not member_id:
        return
    member = coordinator.data.members.get(member_id)
    if member is None:
        return
    await _handlers(coordinator).async_notify(
        _member_services(coordinator, {member_id}),
        f"Goedgekeurd! +{task.punten} punten",
        f"'{task.titel}' is goedgekeurd. Je hebt nu {member.punten_saldo} punten.",
        tag=f"familypoints_task_{instance_id}",
    )


async def async_notify_task_rejected(
    coordinator: Any,
    instance_id: str,
    reason: str = "",
    member_id: str | None = None,
) -> None:
    """Notify the member that a rejected task is open again."""
    task = coordinator.data.task_instances[instance_id]
    member_id = member_id or task.uitgevoerd_door_user_id
    if not member_id:
        return
    detail = reason or task.afkeur_reden or "Afgekeurd door een ouder."
    await _handlers(coordinator).async_notify(
        _member_services(coordinator, {member_id}),
        "Taak afgekeurd",
        f"'{task.titel}' staat weer open. {detail}",
        tag=f"familypoints_task_{instance_id}",
    )


async def async_notify_reward_claimed(coordinator: Any, claim_id: str) -> None:
    """Notify all parents that a reward is ready for fulfilment."""
    claim = coordinator.data.reward_claims[claim_id]
    member = coordinator.data.members.get(claim.user_id)
    member_name = member.weergavenaam if member else "Een gezinslid"
    await _handlers(coordinator).async_notify(
        _member_services(coordinator, _parents(coordinator)),
        "Beloning ingewisseld",
        (
            f"{member_name} heeft '{claim.reward_titel}' "
            f"({claim.kosten} ptn) ingewisseld!"
        ),
        actions=[
            {
                "action": actionable_id("FULFILL", claim_id),
                "title": "Markeer als uitgekeerd",
            }
        ],
        tag=f"familypoints_reward_{claim_id}",
    )


async def async_send_reminders(
    coordinator: Any, now: Any = None
) -> None:
    """Send each child a reminder containing that member's open tasks."""
    del now
    for member in coordinator.data.members.values():
        if not member.actief or member.rol != ROLE_CHILD:
            continue
        titles = [
            task.titel
            for task in coordinator.data.task_instances.values()
            if task.status == TASK_OPEN
            and member.ha_user_id in task.toegewezen_user_ids
        ]
        if not titles:
            continue
        count = len(titles)
        label = "taak open" if count == 1 else "taken open"
        await _handlers(coordinator).async_notify(
            _member_services(coordinator, {member.ha_user_id}),
            f"Nog {count} {label}",
            f"Vergeet vandaag niet: {', '.join(titles)}.",
            tag=f"familypoints_reminder_{member.ha_user_id}",
        )


async def async_send_week_summary(
    coordinator: Any, now: Any = None
) -> None:
    """Send a Dutch weekly ranking and completed-task total to everyone."""
    now = dt_util.as_local(now or dt_util.now())
    week_start = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    completed = sum(
        task.status == TASK_APPROVED
        and (reviewed := dt_util.parse_datetime(task.beoordeeld_op or ""))
        and dt_util.as_local(reviewed) >= week_start
        for task in coordinator.data.task_instances.values()
    )
    ranking = sorted(
        (
            member
            for member in coordinator.data.members.values()
            if member.actief
        ),
        key=lambda member: (-member.score_week, member.weergavenaam.casefold()),
    )
    if ranking:
        champion = ranking[0]
        champion_text = (
            f"🏆 Weekkampioen: {champion.weergavenaam} "
            f"({champion.score_week} ptn)! "
        )
        top_three = ", ".join(
            f"{index}. {member.weergavenaam} ({member.score_week} ptn)"
            for index, member in enumerate(ranking[:3], start=1)
        )
    else:
        champion_text = ""
        top_three = "Nog geen deelnemers."
    await _handlers(coordinator).async_notify(
        _member_services(
            coordinator,
            {
                member.ha_user_id
                for member in coordinator.data.members.values()
                if member.actief
            },
        ),
        "FamilyPoints Weekoverzicht",
        f"{champion_text}Top 3: {top_three}. Samen {completed} taken afgerond.",
        tag=f"familypoints_week_{now.isocalendar().year}_{now.isocalendar().week}",
    )
