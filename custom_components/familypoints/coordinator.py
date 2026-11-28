"""Coordinator and model-level operations for FamilyPoints."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, time, timedelta
import logging
import re
from typing import Any
from uuid import uuid4

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    AI_APPROVED,
    AI_DECISION_AUTONOMOUS,
    ASSIGNMENT_FIRST_WINS,
    ASSIGNMENT_INDIVIDUAL,
    CLAIM_FULFILLED,
    CLAIM_REQUESTED,
    DEFAULT_AI_CONFIDENCE,
    DOMAIN,
    EXPIRY_RESET,
    LEDGER_BONUS,
    LEDGER_PENALTY,
    LEDGER_REWARD,
    LEDGER_TASK,
    REPEAT_DAILY,
    REPEAT_INTERVAL,
    REPEAT_ONCE,
    REPEAT_WEEKLY,
    ROLE_PARENT,
    TASK_APPROVED,
    TASK_EXPIRED,
    TASK_OPEN,
    TASK_PENDING,
    TASK_REJECTED,
)
from .models import (
    AIJudgement,
    FamilyPointsData,
    LedgerEntry,
    Member,
    Reward,
    RewardClaim,
    TaskInstance,
    TaskTemplate,
)
from .store import FamilyPointsStore

_LOGGER = logging.getLogger(__name__)

TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?$")
WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class FamilyPointsCoordinator(DataUpdateCoordinator[FamilyPointsData]):
    """Own FamilyPoints storage, scheduling and all model mutations."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=1),
            always_update=True,
        )
        self.entry = entry
        self.store = FamilyPointsStore(hass)
        self.model = FamilyPointsData.defaults()
        self._loaded = False
        self._mutation_lock = asyncio.Lock()
        self._tick_marks: set[str] = set()
        self._action_unsubs: list[Callable[[], Any]] = []

    @property
    def settings(self) -> dict[str, Any]:
        """Return merged current config and options."""
        return {**dict(self.entry.data), **dict(self.entry.options)}

    @property
    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-safe frontend snapshot."""
        result = {**self.model.to_dict(), "settings": self._public_settings()}
        for instance_id, task in result["task_instances"].items():
            model_task = self.model.task_instances.get(instance_id)
            template = (
                self.model.task_templates.get(model_task.template_id)
                if model_task and model_task.template_id
                else None
            )
            if template is None:
                continue
            task.update(
                {
                    "goedkeuring_vereist": template.goedkeuring_vereist,
                    "foto_verplicht": template.foto_verplicht,
                    "ai_beoordeling_actief": template.ai_beoordeling_actief,
                }
            )
        return result

    def _public_settings(self) -> dict[str, Any]:
        result = self.settings.copy()
        result.pop("members", None)
        return result

    @callback
    def async_shutdown_actions(self) -> None:
        """Release listeners registered by optional action modules."""
        for unsubscribe in self._action_unsubs:
            unsubscribe()
        self._action_unsubs.clear()
        for service in tuple(self.hass.services.async_services().get(DOMAIN, {})):
            self.hass.services.async_remove(DOMAIN, service)
        self._loaded = False

    def add_action_unsub(self, unsubscribe: Callable[[], Any] | None) -> None:
        """Register an optional action-module listener for unload."""
        if unsubscribe:
            self._action_unsubs.append(unsubscribe)

    async def _async_update_data(self) -> FamilyPointsData:
        """Load once, run the minute tick, and expose a fresh snapshot."""
        if not self._loaded:
            async with self._mutation_lock:
                if not self._loaded:
                    self.model = await self.store.async_load()
                    self._merge_configured_members()
                    self._loaded = True
        await self.async_tick(dt_util.now())
        return self.model

    def _merge_configured_members(self) -> None:
        """Apply config members without overwriting balances or historical data."""
        configured = self.settings.get("members", {})
        if not isinstance(configured, Mapping):
            return
        configured_ids = set(configured)
        for user_id, raw in configured.items():
            if not isinstance(raw, Mapping):
                continue
            existing = self.model.members.get(user_id)
            member = Member.from_dict(raw, default_id=user_id)
            if existing:
                member.punten_saldo = existing.punten_saldo
                member.score_week = existing.score_week
                member.score_maand = existing.score_maand
                member.score_jaar = existing.score_jaar
                member.actieve_beloning_id = existing.actieve_beloning_id
            self.model.members[user_id] = member
        for member_id, member in self.model.members.items():
            member.actief = member_id in configured_ids

    async def async_config_changed(self) -> None:
        """Re-read entry options after an options-flow update."""
        async with self._mutation_lock:
            self._merge_configured_members()
            await self._async_commit_locked()

    async def async_tick(self, now: datetime | None = None) -> bool:
        """Run task generation, resets, reminders and cleanup once per minute."""
        now = dt_util.as_local(now or dt_util.now())
        async with self._mutation_lock:
            changed = self._generate_due_tasks(now)
            minute_key = now.strftime("%Y-%m-%d %H:%M")
            if minute_key not in self._tick_marks:
                self._tick_marks.add(minute_key)
                changed = self._run_periodic(now) or changed
            if changed:
                await self._async_commit_locked()
            return changed

    async def _async_commit_locked(self) -> None:
        await self.store.async_save(self.model)
        self.async_set_updated_data(self.model)
        self.hass.bus.async_fire(f"{DOMAIN}_updated", self.snapshot)

    async def async_commit(self) -> dict[str, Any]:
        """Persist all in-memory changes and notify listeners."""
        async with self._mutation_lock:
            await self._async_commit_locked()
            return self.snapshot

    async def async_generate_due_tasks(self, now: datetime | None = None) -> list[str]:
        """Generate tasks due now and return new instance IDs."""
        now = dt_util.as_local(now or dt_util.now())
        async with self._mutation_lock:
            before = set(self.model.task_instances)
            if self._generate_due_tasks(now):
                await self._async_commit_locked()
            return list(set(self.model.task_instances) - before)

    def _template_due(self, template: TaskTemplate, now: datetime) -> bool:
        if not template.actief:
            return False
        rule = template.herhaling
        if rule.type == REPEAT_ONCE:
            scheduled = self._parse_time(rule.tijd or "")
            if scheduled and (now.hour, now.minute) != (
                scheduled.hour,
                scheduled.minute,
            ):
                return False
            return not any(
                item.template_id == template.template_id
                for item in self.model.task_instances.values()
            )
        scheduled = self._parse_time(rule.tijd or "00:00") or time()
        if (now.hour, now.minute) != (scheduled.hour, scheduled.minute):
            return False
        instances = sorted(
            (
                item
                for item in self.model.task_instances.values()
                if item.template_id == template.template_id
            ),
            key=lambda item: item.aangemaakt_op,
            reverse=True,
        )
        if not instances:
            return True
        latest = dt_util.parse_datetime(instances[0].aangemaakt_op)
        latest_local = dt_util.as_local(latest) if latest else None
        if latest_local and latest_local.date() == now.date():
            return False
        if rule.type == REPEAT_DAILY:
            return True
        if rule.type == REPEAT_WEEKLY:
            return WEEKDAY_NAMES[now.weekday()] in (rule.dagen or WEEKDAY_NAMES)
        if rule.type == REPEAT_INTERVAL:
            if latest_local is None:
                return True
            return now.date() >= latest_local.date() + timedelta(
                days=max(1, rule.interval_dagen or 1)
            )
        return False

    def _generate_due_tasks(self, now: datetime) -> bool:
        changed = False
        for template in self.model.task_templates.values():
            if not self._template_due(template, now):
                continue
            self._create_tasks_for_template(template, now)
            if template.herhaling.verloop_beleid == EXPIRY_RESET:
                for instance in self.model.task_instances.values():
                    created = dt_util.parse_datetime(instance.aangemaakt_op)
                    if (
                        instance.template_id == template.template_id
                        and instance.status in (TASK_OPEN, TASK_PENDING)
                        and created
                        and dt_util.as_local(created).date() != now.date()
                    ):
                        instance.status = TASK_EXPIRED
                        instance.beoordeeld_op = now.isoformat()
            changed = True
        return changed

    def _create_tasks_for_template(
        self, template: TaskTemplate, now: datetime
    ) -> list[str]:
        """Create the concrete instances for one template and return their IDs."""
        groups = self._assignment_groups(template)
        created_ids: list[str] = []
        for group in groups:
            created_ids.append(self._create_task_for_group(template, group, now))
        return created_ids

    def _assignment_groups(self, template: TaskTemplate) -> list[list[str]]:
        """Return the active assignment groups represented by a template."""
        assigned = [
            user_id
            for user_id in template.toegewezen_user_ids
            if (member := self.model.members.get(user_id)) and member.actief
        ]
        if not assigned:
            return []
        if template.toewijzingsmodus == ASSIGNMENT_FIRST_WINS:
            groups = [assigned]
        elif template.toewijzingsmodus == ASSIGNMENT_INDIVIDUAL:
            groups = [[assigned[0]]]
        else:
            groups = [[user_id] for user_id in assigned]
        return groups

    def _create_task_for_group(
        self, template: TaskTemplate, group: list[str], now: datetime
    ) -> str:
        instance_id = uuid4().hex
        self.model.task_instances[instance_id] = TaskInstance(
            instance_id=instance_id,
            template_id=template.template_id,
            titel=template.titel,
            beschrijving=template.beschrijving,
            icoon=template.icoon,
            punten=template.punten,
            toewijzingsmodus=template.toewijzingsmodus,
            toegewezen_user_ids=list(group),
            aangemaakt_op=now.isoformat(),
        )
        return instance_id

    def _sync_open_tasks_from_template(
        self, template: TaskTemplate, now: datetime
    ) -> bool:
        """Apply template edits to every task that is still open."""
        open_tasks = [
            task
            for task in self.model.task_instances.values()
            if task.template_id == template.template_id and task.status == TASK_OPEN
        ]
        if not open_tasks:
            return False
        groups = self._assignment_groups(template)
        for task, group in zip(open_tasks, groups):
            task.titel = template.titel
            task.beschrijving = template.beschrijving
            task.icoon = template.icoon
            task.punten = template.punten
            task.toewijzingsmodus = template.toewijzingsmodus
            task.toegewezen_user_ids = list(group)
        for task in open_tasks[len(groups) :]:
            self.model.task_instances.pop(task.instance_id, None)
        for group in groups[len(open_tasks) :]:
            self._create_task_for_group(template, group, now)
        return True

    def _run_periodic(self, now: datetime) -> bool:
        changed = False
        reminder = self.settings.get("reminder_time", "19:00")
        if self._is_time(now, reminder):
            self._schedule_optional_action("notifications", "async_send_reminders", now)
        if now.weekday() == 6 and self._is_time(
            now, self.settings.get("week_summary_time", "20:00")
        ):
            self._schedule_optional_action(
                "notifications", "async_send_week_summary", now
            )
        if now.hour == 23 and now.minute == 59:
            if now.weekday() == 6:
                for member in self.model.members.values():
                    member.score_week = 0
                changed = True
            tomorrow = now.date() + timedelta(days=1)
            if tomorrow.day == 1:
                for member in self.model.members.values():
                    member.score_maand = 0
                changed = True
            if tomorrow.month == 1 and tomorrow.day == 1:
                for member in self.model.members.values():
                    member.score_jaar = 0
                changed = True
        if now.hour == 3 and now.minute == 0:
            cutoff_task = now - timedelta(days=30)
            cutoff_ledger = now - timedelta(days=90)
            old_tasks = [
                item_id
                for item_id, item in self.model.task_instances.items()
                if item.status in (TASK_APPROVED, TASK_REJECTED, TASK_EXPIRED)
                and self._is_older(item.beoordeeld_op or item.afgemeld_op, cutoff_task)
            ]
            for item_id in old_tasks:
                self.model.task_instances.pop(item_id)
            original_ledger = len(self.model.ledger)
            self.model.ledger[:] = [
                entry
                for entry in self.model.ledger
                if not self._is_older(entry.tijdstip, cutoff_ledger)
            ]
            changed = (
                bool(old_tasks or len(self.model.ledger) != original_ledger)
                or changed
            )
            self._schedule_optional_action("upload", "async_cleanup_uploads", 14)
        return changed

    def _schedule_optional_action(self, module: str, name: str, *args: Any) -> None:
        """Call a future action module without making core setup depend on it."""
        async def runner() -> None:
            try:
                imported = __import__(f"{__package__}.{module}", fromlist=[name])
                action = getattr(imported, name, None)
                if action:
                    result = action(self, *args)
                    if isinstance(result, Awaitable):
                        await result
            except (ImportError, AttributeError):
                return
            except Exception:  # Optional integrations must not break the tick.
                _LOGGER.exception(
                    "Optional FamilyPoints action %s.%s failed", module, name
                )

        self.hass.async_create_task(runner(), f"{DOMAIN}_{module}_{name}")

    @staticmethod
    def _is_time(now: datetime, value: Any) -> bool:
        parsed = FamilyPointsCoordinator._parse_time(str(value))
        return parsed is not None and (now.hour, now.minute) == (
            parsed.hour,
            parsed.minute,
        )

    @staticmethod
    def _parse_time(value: str) -> time | None:
        if not TIME_PATTERN.fullmatch(value):
            return None
        try:
            return time.fromisoformat(value)
        except ValueError:
            return None

    @staticmethod
    def _is_older(value: str | None, cutoff: datetime) -> bool:
        parsed = dt_util.parse_datetime(value) if value else None
        return parsed is not None and dt_util.as_local(parsed) < cutoff

    def get_member(self, user_id: str) -> Member:
        """Return an active member or raise."""
        if not self._loaded:
            raise HomeAssistantError("FamilyPoints is niet geladen")
        member = self.model.members.get(user_id)
        if not member or not member.actief:
            raise HomeAssistantError(
                f"Home Assistant-gebruiker {user_id} is geen FamilyPoints-lid"
            )
        return member

    def require_parent(self, actor_user_id: str | None) -> Member:
        """Require an active parent actor."""
        if not actor_user_id:
            raise HomeAssistantError(
                "Deze actie vereist een aangemelde Home Assistant-gebruiker"
            )
        member = self.get_member(actor_user_id)
        if member.rol != ROLE_PARENT:
            raise HomeAssistantError("Alleen een ouder kan deze actie uitvoeren")
        return member

    def _task(self, instance_id: str) -> TaskInstance:
        try:
            return self.model.task_instances[instance_id]
        except KeyError as err:
            raise HomeAssistantError(f"Onbekende taak: {instance_id}") from err

    async def async_submit_task(
        self, instance_id: str, actor_user_id: str | None, foto_url: str | None = None
    ) -> dict[str, Any]:
        """Submit an assigned task, optionally running future AI judgement."""
        async with self._mutation_lock:
            self.get_member(actor_user_id or "")
            task = self._task(instance_id)
            if actor_user_id not in task.toegewezen_user_ids:
                raise HomeAssistantError(
                    "Deze taak is niet aan dit gezinslid toegewezen"
                )
            if task.status != TASK_OPEN:
                raise HomeAssistantError("Deze taak is niet meer open")
            template = (
                self.model.task_templates.get(task.template_id)
                if task.template_id
                else None
            )
            if template and template.foto_verplicht and not foto_url:
                raise HomeAssistantError("Voor deze taak is fotobewijs verplicht")
            task.uitgevoerd_door_user_id = actor_user_id
            task.afgemeld_op = dt_util.now().isoformat()
            task.foto_url = foto_url
            task.afkeur_reden = None
            task.status = TASK_PENDING
            if template and template.ai_beoordeling_actief and foto_url:
                judgement = await self._async_judge_task(task)
                task.ai_oordeel = judgement
            autonomous = (
                task.ai_oordeel
                and task.ai_oordeel.status == AI_APPROVED
                and task.ai_oordeel.zekerheid
                >= float(
                    self.settings.get(
                        "ai_confidence",
                        self.settings.get(
                            "ai_confidence_threshold", DEFAULT_AI_CONFIDENCE
                        ),
                    )
                )
                and self.settings.get(
                    "ai_decision_mode",
                    self.settings.get("ai_beoordelingsmodus"),
                )
                == AI_DECISION_AUTONOMOUS
            )
            if template and (not template.goedkeuring_vereist or autonomous):
                self._approve_locked(task, actor_user_id or "")
                self._schedule_optional_action(
                    "notifications", "async_notify_task_approved", task.instance_id
                )
            else:
                self._schedule_optional_action(
                    "notifications", "async_notify_task_submitted", task.instance_id
                )
            await self._async_commit_locked()
            return task.to_dict()

    async def _async_judge_task(
        self, task: TaskInstance
    ) -> AIJudgement | None:
        try:
            from . import ai_judge

            judge = getattr(ai_judge, "async_judge_photo", None)
            if judge:
                result = await judge(
                    self.hass, self, task.instance_id, task.foto_url or ""
                )
                return (
                    AIJudgement.from_dict(result)
                    if isinstance(result, Mapping)
                    else result
                )
        except ImportError:
            pass
        except Exception:
            _LOGGER.exception("AI-beoordeling van taak %s is mislukt", task.instance_id)
        return None

    def _approve_locked(self, task: TaskInstance, actor_user_id: str) -> None:
        if task.status == TASK_APPROVED:
            raise HomeAssistantError("Deze taak is al goedgekeurd")
        actor = self.get_member(task.uitgevoerd_door_user_id or actor_user_id)
        task.status = TASK_APPROVED
        task.beoordeeld_op = dt_util.now().isoformat()
        task.beoordeeld_door_user_id = actor_user_id
        self._add_points_locked(
            actor.ha_user_id,
            task.punten,
            LEDGER_TASK,
            task.titel,
            actor_user_id,
        )

    async def async_approve_task(
        self, instance_id: str, actor_user_id: str | None
    ) -> dict[str, Any]:
        """Approve a submitted task as a parent."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            task = self._task(instance_id)
            if task.status != TASK_PENDING:
                raise HomeAssistantError("Deze taak wacht niet op goedkeuring")
            self._approve_locked(task, actor_user_id or "")
            self._schedule_optional_action(
                "notifications", "async_notify_task_approved", task.instance_id
            )
            await self._async_commit_locked()
            return task.to_dict()

    async def async_reject_task(
        self, instance_id: str, actor_user_id: str | None, reason: str = ""
    ) -> dict[str, Any]:
        """Reject a submitted task and reopen it."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            task = self._task(instance_id)
            if task.status != TASK_PENDING:
                raise HomeAssistantError("Deze taak wacht niet op goedkeuring")
            task.status = TASK_OPEN
            task.beoordeeld_op = dt_util.now().isoformat()
            task.beoordeeld_door_user_id = actor_user_id
            task.afkeur_reden = reason or "Afgekeurd door een ouder."
            recipient_id = task.uitgevoerd_door_user_id
            task.uitgevoerd_door_user_id = None
            task.afgemeld_op = None
            self._schedule_optional_action(
                "notifications",
                "async_notify_task_rejected",
                task.instance_id,
                task.afkeur_reden,
                recipient_id,
            )
            await self._async_commit_locked()
            return task.to_dict()

    async def async_reactivate_task(
        self, instance_id: str, actor_user_id: str | None
    ) -> dict[str, Any]:
        """Create a new execution without changing the approved one or its points."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            task = self._task(instance_id)
            if task.status != TASK_APPROVED:
                raise HomeAssistantError(
                    "Alleen goedgekeurde taken kunnen opnieuw worden geactiveerd"
                )
            template = self.model.task_templates.get(task.template_id or "")
            if not template or not template.actief:
                raise HomeAssistantError(
                    "Het taaksjabloon bestaat niet meer of is niet actief"
                )
            assigned = [
                user_id
                for user_id in task.toegewezen_user_ids
                if (member := self.model.members.get(user_id)) and member.actief
            ]
            if not assigned:
                raise HomeAssistantError("Er zijn geen actieve gezinsleden voor deze taak")
            if any(
                item.template_id == task.template_id
                and item.status in (TASK_OPEN, TASK_PENDING)
                and set(item.toegewezen_user_ids).intersection(assigned)
                for item in self.model.task_instances.values()
            ):
                raise HomeAssistantError(
                    "Deze taak staat voor een deelnemer al open of wacht op goedkeuring"
                )
            new_task = TaskInstance(
                instance_id=uuid4().hex,
                template_id=task.template_id,
                titel=task.titel,
                beschrijving=task.beschrijving,
                icoon=task.icoon,
                punten=task.punten,
                toewijzingsmodus=task.toewijzingsmodus,
                toegewezen_user_ids=assigned,
                aangemaakt_op=dt_util.now().isoformat(),
            )
            self.model.task_instances[new_task.instance_id] = new_task
            await self._async_commit_locked()
            return new_task.to_dict()

    async def async_adjust_points(
        self,
        ha_user_id: str,
        points: int,
        reason: str,
        actor_user_id: str | None,
    ) -> dict[str, Any]:
        """Apply a parent-authorized bonus or penalty."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            self._add_points_locked(
                ha_user_id,
                int(points),
                LEDGER_BONUS if points > 0 else LEDGER_PENALTY,
                reason,
                actor_user_id or "",
            )
            await self._async_commit_locked()
            return self.get_member(ha_user_id).to_dict()

    def _add_points_locked(
        self, ha_user_id: str, points: int, kind: str, reason: str, actor: str
    ) -> None:
        member = self.get_member(ha_user_id)
        member.punten_saldo = max(0, member.punten_saldo + points)
        member.score_week += points
        member.score_maand += points
        member.score_jaar += points
        self.model.ledger.append(
            LedgerEntry(
                id=uuid4().hex,
                tijdstip=dt_util.now().isoformat(),
                user_id=ha_user_id,
                actor_user_id=actor,
                mutatie=points,
                type=kind,
                omschrijving=reason,
            )
        )

    async def async_select_reward(
        self, reward_id: str, actor_user_id: str | None
    ) -> dict[str, Any]:
        """Set a member's active reward goal."""
        async with self._mutation_lock:
            member = self.get_member(actor_user_id or "")
            reward = self._visible_reward(reward_id, member.ha_user_id)
            member.actieve_beloning_id = reward.reward_id
            await self._async_commit_locked()
            return member.to_dict()

    def _visible_reward(self, reward_id: str, member_id: str) -> Reward:
        reward = self.model.rewards.get(reward_id)
        if (
            not reward
            or not reward.actief
            or (
                "all" not in reward.zichtbaar_voor_user_ids
                and member_id not in reward.zichtbaar_voor_user_ids
            )
        ):
            raise HomeAssistantError(f"Beloning {reward_id} is niet beschikbaar")
        return reward

    async def async_redeem_reward(
        self, reward_id: str, actor_user_id: str | None
    ) -> dict[str, Any]:
        """Deduct points and create a reward claim."""
        async with self._mutation_lock:
            member = self.get_member(actor_user_id or "")
            reward = self._visible_reward(reward_id, member.ha_user_id)
            if member.punten_saldo < reward.kosten:
                raise HomeAssistantError("Onvoldoende punten voor deze beloning")
            member.punten_saldo -= reward.kosten
            claim_id = uuid4().hex
            claim = RewardClaim(
                claim_id=claim_id,
                reward_id=reward.reward_id,
                reward_titel=reward.titel,
                kosten=reward.kosten,
                user_id=member.ha_user_id,
                status=CLAIM_REQUESTED,
                aangevraagd_op=dt_util.now().isoformat(),
            )
            self.model.reward_claims[claim_id] = claim
            self.model.ledger.append(
                LedgerEntry(
                    id=uuid4().hex,
                    tijdstip=claim.aangevraagd_op,
                    user_id=member.ha_user_id,
                    actor_user_id=member.ha_user_id,
                    mutatie=-reward.kosten,
                    type=LEDGER_REWARD,
                    omschrijving=reward.titel,
                )
            )
            self._schedule_optional_action(
                "notifications", "async_notify_reward_claimed", claim_id
            )
            await self._async_commit_locked()
            return claim.to_dict()

    async def async_fulfill_reward(
        self, claim_id: str, actor_user_id: str | None
    ) -> dict[str, Any]:
        """Mark a requested reward as fulfilled by a parent."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            claim = self.model.reward_claims.get(claim_id)
            if claim is None:
                raise HomeAssistantError(f"Onbekende inwisseling: {claim_id}")
            if claim.status == CLAIM_FULFILLED:
                raise HomeAssistantError("Deze beloning is al uitgekeerd")
            claim.status = CLAIM_FULFILLED
            claim.uitgekeerd_op = dt_util.now().isoformat()
            claim.uitgekeerd_door_user_id = actor_user_id
            await self._async_commit_locked()
            return claim.to_dict()

    async def async_save_task_template(
        self,
        template_id: str | None,
        actor_user_id: str | None,
        data: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Create or update a task template."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            raw = dict(data)
            create_now = bool(raw.pop("direct_aanmaken", False))
            template_id = str(template_id or raw.get("template_id") or uuid4().hex)
            raw["template_id"] = template_id
            template = TaskTemplate.from_dict(raw, default_id=template_id)
            if template.toewijzingsmodus == ASSIGNMENT_FIRST_WINS:
                template.toegewezen_user_ids = [
                    member.ha_user_id
                    for member in self.model.members.values()
                    if member.actief
                ]
            if (
                template.toewijzingsmodus == ASSIGNMENT_INDIVIDUAL
                and len(template.toegewezen_user_ids) != 1
            ):
                raise HomeAssistantError(
                    "Een individuele taak moet aan precies één kind worden toegewezen"
                )
            invalid = [
                user_id
                for user_id in template.toegewezen_user_ids
                if user_id not in self.model.members
            ]
            if invalid or not template.titel or not template.toegewezen_user_ids:
                raise HomeAssistantError(
                    "Taaksjabloon bevat ongeldige gezinsleden, geen deelnemers of geen titel"
                )
            self.model.task_templates[template_id] = template
            synced = self._sync_open_tasks_from_template(template, dt_util.now())
            if (
                create_now
                and template.herhaling.type == REPEAT_ONCE
                and not synced
                and not any(
                    instance.template_id == template_id
                    for instance in self.model.task_instances.values()
                )
            ):
                if not self._create_tasks_for_template(template, dt_util.now()):
                    raise HomeAssistantError(
                        "Er kon geen concrete taak voor actieve kinderen worden aangemaakt"
                    )
            await self._async_commit_locked()
            return template.to_dict()

    async def async_delete_task_template(
        self, template_id: str, actor_user_id: str | None
    ) -> bool:
        """Deactivate a template while retaining its historical instances."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            template = self.model.task_templates.get(template_id)
            if template is None:
                raise HomeAssistantError(f"Onbekend taaksjabloon: {template_id}")
            template.actief = False
            await self._async_commit_locked()
            return True

    async def async_delete_task_instance(
        self, instance_id: str, actor_user_id: str | None
    ) -> bool:
        """Remove one task instance; useful for correcting an erroneous template."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            self._task(instance_id)
            del self.model.task_instances[instance_id]
            await self._async_commit_locked()
            return True

    async def async_save_reward(
        self, reward_id: str | None, actor_user_id: str | None, data: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Create or update a reward."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            raw = dict(data)
            reward_id = str(reward_id or raw.get("reward_id") or uuid4().hex)
            raw["reward_id"] = reward_id
            reward = Reward.from_dict(raw, default_id=reward_id)
            if not reward.titel:
                raise HomeAssistantError("Beloning heeft geen titel")
            self.model.rewards[reward_id] = reward
            await self._async_commit_locked()
            return reward.to_dict()

    async def async_delete_reward(
        self, reward_id: str, actor_user_id: str | None
    ) -> bool:
        """Deactivate a reward while retaining claims and goals."""
        async with self._mutation_lock:
            self.require_parent(actor_user_id)
            reward = self.model.rewards.get(reward_id)
            if reward is None:
                raise HomeAssistantError(f"Onbekende beloning: {reward_id}")
            reward.actief = False
            await self._async_commit_locked()
            return True

    async def async_set_task_photo(
        self, instance_id: str, actor_user_id: str, foto_url: str
    ) -> dict[str, Any]:
        """Attach a validated upload URL to an assigned task."""
        async with self._mutation_lock:
            self.get_member(actor_user_id)
            task = self._task(instance_id)
            if actor_user_id not in task.toegewezen_user_ids:
                raise HomeAssistantError(
                    "Deze taak is niet aan dit gezinslid toegewezen"
                )
            if task.status != TASK_OPEN:
                raise HomeAssistantError("Deze taak is niet meer open")
            task.foto_url = foto_url
            await self._async_commit_locked()
            return task.to_dict()

    async def async_save_model(
        self, data: FamilyPointsData | None = None
    ) -> dict[str, Any]:
        """Persist the complete validated model."""
        if data is not None:
            self.model = data
        return await self.async_commit()

    def get_task(self, instance_id: str) -> TaskInstance:
        """Return one task instance."""
        return self._task(instance_id)

    def get_tasks(self, member_id: str | None = None) -> list[TaskInstance]:
        """Return tasks, optionally scoped to one member."""
        tasks = self.model.task_instances.values()
        if member_id is None:
            return list(tasks)
        return [
            task
            for task in tasks
            if member_id in task.toegewezen_user_ids
            or member_id == task.uitgevoerd_door_user_id
        ]

    async_report_task = async_submit_task
    async_select_goal = async_select_reward
    async_claim_reward = async_redeem_reward

    # Short compatibility aliases for action modules built against the Dutch API.
    async_taak_afmelden = async_submit_task
    async_taak_goedkeuren = async_approve_task
    async_taak_afkeuren = async_reject_task
    async_punten_aanpassen = async_adjust_points
    async_spaardoel_kiezen = async_select_reward
    async_beloning_inwisselen = async_redeem_reward
    async_beloning_uitkeren = async_fulfill_reward
    async_taak_sjabloon_opslaan = async_save_task_template
    async_taak_sjabloon_verwijderen = async_delete_task_template
    async_taak_verwijderen = async_delete_task_instance
    async_beloning_opslaan = async_save_reward
    async_beloning_verwijderen = async_delete_reward

