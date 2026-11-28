"""Getypte datamodellen voor de persistente FamilyPoints-gegevens."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, TypeAlias

from .const import (
    AI_DECISION_ADVICE,
    AI_JUDGEMENTS,
    AI_MODE_OFF,
    AI_UNCERTAIN,
    ASSIGNMENT_INDIVIDUAL,
    ASSIGNMENT_MODES,
    CLAIM_REQUESTED,
    CLAIM_STATUSES,
    DEFAULT_ACCENT_COLOR,
    DEFAULT_AVATAR_ICON,
    EXPIRY_POLICIES,
    EXPIRY_REMAINS,
    LEDGER_TASK,
    LEDGER_TYPES,
    REPEAT_ONCE,
    REPEAT_TYPES,
    ROLE_CHILD,
    ROLES,
    TASK_OPEN,
    TASK_STATUSES,
    WEEKDAYS,
)

JsonValue: TypeAlias = type(None) | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, Any]


def _mapping(value: Any) -> Mapping[str, Any]:
    """Retourneer een mapping, of een lege mapping voor ongeldige invoer."""
    return value if isinstance(value, Mapping) else {}


def _text(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return default
    return str(value)


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    value = _text(value)
    return value or None


def _integer(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result


def _boolean(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "ja", "1", "on", "yes"):
            return True
        if lowered in ("false", "nee", "0", "off", "no"):
            return False
    return default


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list | tuple | set):
        return []
    return list(dict.fromkeys(_text(item) for item in value if _text(item)))


def _choice(value: Any, choices: tuple[str, ...], default: str) -> str:
    candidate = _text(value)
    return candidate if candidate in choices else default


def _collection(value: Any) -> list[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        return [
            {**_mapping(item), "_storage_key": _text(key)}
            for key, item in value.items()
            if isinstance(item, Mapping)
        ]
    if isinstance(value, list | tuple):
        return [_mapping(item) for item in value if isinstance(item, Mapping)]
    return []


@dataclass(slots=True)
class Member:
    """Een aan een Home Assistant-account gekoppeld gezinslid."""

    ha_user_id: str = ""
    weergavenaam: str = ""
    rol: str = ROLE_CHILD
    actief: bool = True
    accentkleur: str = DEFAULT_ACCENT_COLOR
    avatar_icoon: str = DEFAULT_AVATAR_ICON
    notify_services: list[str] = field(default_factory=list)
    punten_saldo: int = 0
    score_week: int = 0
    score_maand: int = 0
    score_jaar: int = 0
    actieve_beloning_id: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, default_id: str = "") -> Member:
        raw = _mapping(data)
        user_id = _text(raw.get("ha_user_id", raw.get("user_id", default_id)))
        return cls(
            ha_user_id=user_id,
            weergavenaam=_text(raw.get("weergavenaam"), user_id),
            rol=_choice(raw.get("rol"), ROLES, ROLE_CHILD),
            actief=_boolean(raw.get("actief"), True),
            accentkleur=_text(raw.get("accentkleur"), DEFAULT_ACCENT_COLOR),
            avatar_icoon=_text(raw.get("avatar_icoon"), DEFAULT_AVATAR_ICON),
            notify_services=_strings(raw.get("notify_services")),
            punten_saldo=max(0, _integer(raw.get("punten_saldo"))),
            score_week=_integer(raw.get("score_week")),
            score_maand=_integer(raw.get("score_maand")),
            score_jaar=_integer(raw.get("score_jaar")),
            actieve_beloning_id=_optional_text(raw.get("actieve_beloning_id")),
        )

    def to_dict(self) -> JsonObject:
        return {
            "ha_user_id": self.ha_user_id,
            "weergavenaam": self.weergavenaam,
            "rol": self.rol,
            "actief": self.actief,
            "accentkleur": self.accentkleur,
            "avatar_icoon": self.avatar_icoon,
            "notify_services": list(self.notify_services),
            "punten_saldo": max(0, self.punten_saldo),
            "score_week": self.score_week,
            "score_maand": self.score_maand,
            "score_jaar": self.score_jaar,
            "actieve_beloning_id": self.actieve_beloning_id,
        }


@dataclass(slots=True)
class RepeatRule:
    """Herhalingsregel van een taaksjabloon."""

    type: str = REPEAT_ONCE
    tijd: str | None = None
    dagen: list[str] = field(default_factory=list)
    interval_dagen: int | None = None
    verloop_beleid: str = EXPIRY_REMAINS

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> RepeatRule:
        raw = _mapping(data)
        days = [
            day
            for day in _strings(raw.get("dagen"))
            if day in WEEKDAYS
        ]
        interval = raw.get("interval_dagen")
        return cls(
            type=_choice(raw.get("type"), REPEAT_TYPES, REPEAT_ONCE),
            tijd=_optional_text(raw.get("tijd")),
            dagen=list(dict.fromkeys(days)),
            interval_dagen=_integer(interval) if interval is not None else None,
            verloop_beleid=_choice(raw.get("verloop_beleid"), EXPIRY_POLICIES, EXPIRY_REMAINS),
        )

    def to_dict(self) -> JsonObject:
        return {
            "type": self.type,
            "tijd": self.tijd,
            "dagen": list(self.dagen),
            "interval_dagen": self.interval_dagen,
            "verloop_beleid": self.verloop_beleid,
        }


@dataclass(slots=True)
class TaskTemplate:
    """Herbruikbare taakdefinitie."""

    template_id: str = ""
    titel: str = ""
    beschrijving: str = ""
    icoon: str = ""
    punten: int = 0
    toewijzingsmodus: str = ASSIGNMENT_INDIVIDUAL
    toegewezen_user_ids: list[str] = field(default_factory=list)
    goedkeuring_vereist: bool = True
    foto_verplicht: bool = False
    ai_beoordeling_actief: bool = False
    ai_criteria: str = ""
    herhaling: RepeatRule = field(default_factory=RepeatRule)
    actief: bool = True

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, default_id: str = "") -> TaskTemplate:
        raw = _mapping(data)
        return cls(
            template_id=_text(raw.get("template_id", raw.get("id", default_id))),
            titel=_text(raw.get("titel")),
            beschrijving=_text(raw.get("beschrijving")),
            icoon=_text(raw.get("icoon")),
            punten=_integer(raw.get("punten")),
            toewijzingsmodus=_choice(
                raw.get("toewijzingsmodus"), ASSIGNMENT_MODES, ASSIGNMENT_INDIVIDUAL
            ),
            toegewezen_user_ids=_strings(raw.get("toegewezen_user_ids")),
            goedkeuring_vereist=_boolean(raw.get("goedkeuring_vereist"), True),
            foto_verplicht=_boolean(raw.get("foto_verplicht")),
            ai_beoordeling_actief=_boolean(raw.get("ai_beoordeling_actief")),
            ai_criteria=_text(raw.get("ai_criteria")),
            herhaling=RepeatRule.from_dict(raw.get("herhaling")),
            actief=_boolean(raw.get("actief"), True),
        )

    def to_dict(self) -> JsonObject:
        return {
            "template_id": self.template_id,
            "titel": self.titel,
            "beschrijving": self.beschrijving,
            "icoon": self.icoon,
            "punten": self.punten,
            "toewijzingsmodus": self.toewijzingsmodus,
            "toegewezen_user_ids": list(self.toegewezen_user_ids),
            "goedkeuring_vereist": self.goedkeuring_vereist,
            "foto_verplicht": self.foto_verplicht,
            "ai_beoordeling_actief": self.ai_beoordeling_actief,
            "ai_criteria": self.ai_criteria,
            "herhaling": self.herhaling.to_dict(),
            "actief": self.actief,
        }


@dataclass(slots=True)
class AIJudgement:
    """Resultaat van een optionele AI-fotobeoordeling."""

    status: str = AI_UNCERTAIN
    zekerheid: float = 0.0
    toelichting: str = ""

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> AIJudgement | None:
        if not isinstance(data, Mapping):
            return None
        raw = _mapping(data)
        return cls(
            status=_choice(raw.get("status"), AI_JUDGEMENTS, AI_UNCERTAIN),
            zekerheid=min(1.0, max(0.0, _number(raw.get("zekerheid")))),
            toelichting=_text(raw.get("toelichting")),
        )

    def to_dict(self) -> JsonObject:
        return {
            "status": self.status,
            "zekerheid": min(1.0, max(0.0, self.zekerheid)),
            "toelichting": self.toelichting,
        }


@dataclass(slots=True)
class TaskInstance:
    """Een concreet (eventueel gedeeld) exemplaar van een taak."""

    instance_id: str = ""
    template_id: str | None = None
    titel: str = ""
    beschrijving: str = ""
    icoon: str = ""
    punten: int = 0
    toewijzingsmodus: str = ASSIGNMENT_INDIVIDUAL
    toegewezen_user_ids: list[str] = field(default_factory=list)
    uitgevoerd_door_user_id: str | None = None
    status: str = TASK_OPEN
    aangemaakt_op: str = ""
    afgemeld_op: str | None = None
    beoordeeld_op: str | None = None
    beoordeeld_door_user_id: str | None = None
    foto_url: str | None = None
    ai_oordeel: AIJudgement | None = None
    afkeur_reden: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, default_id: str = "") -> TaskInstance:
        raw = _mapping(data)
        return cls(
            instance_id=_text(raw.get("instance_id", raw.get("id", default_id))),
            template_id=_optional_text(raw.get("template_id")),
            titel=_text(raw.get("titel")),
            beschrijving=_text(raw.get("beschrijving")),
            icoon=_text(raw.get("icoon")),
            punten=_integer(raw.get("punten")),
            toewijzingsmodus=_choice(
                raw.get("toewijzingsmodus"), ASSIGNMENT_MODES, ASSIGNMENT_INDIVIDUAL
            ),
            toegewezen_user_ids=_strings(raw.get("toegewezen_user_ids")),
            uitgevoerd_door_user_id=_optional_text(raw.get("uitgevoerd_door_user_id")),
            status=_choice(raw.get("status"), TASK_STATUSES, TASK_OPEN),
            aangemaakt_op=_text(raw.get("aangemaakt_op")),
            afgemeld_op=_optional_text(raw.get("afgemeld_op")),
            beoordeeld_op=_optional_text(raw.get("beoordeeld_op")),
            beoordeeld_door_user_id=_optional_text(raw.get("beoordeeld_door_user_id")),
            foto_url=_optional_text(raw.get("foto_url")),
            ai_oordeel=AIJudgement.from_dict(raw.get("ai_oordeel")),
            afkeur_reden=_optional_text(raw.get("afkeur_reden")),
        )

    def to_dict(self) -> JsonObject:
        return {
            "instance_id": self.instance_id,
            "template_id": self.template_id,
            "titel": self.titel,
            "beschrijving": self.beschrijving,
            "icoon": self.icoon,
            "punten": self.punten,
            "toewijzingsmodus": self.toewijzingsmodus,
            "toegewezen_user_ids": list(self.toegewezen_user_ids),
            "uitgevoerd_door_user_id": self.uitgevoerd_door_user_id,
            "status": self.status,
            "aangemaakt_op": self.aangemaakt_op,
            "afgemeld_op": self.afgemeld_op,
            "beoordeeld_op": self.beoordeeld_op,
            "beoordeeld_door_user_id": self.beoordeeld_door_user_id,
            "foto_url": self.foto_url,
            "ai_oordeel": self.ai_oordeel.to_dict() if self.ai_oordeel else None,
            "afkeur_reden": self.afkeur_reden,
        }


@dataclass(slots=True)
class Reward:
    """Een door een gezinslid inwisselbare beloning."""

    reward_id: str = ""
    titel: str = ""
    beschrijving: str = ""
    icoon: str = ""
    kosten: int = 0
    zichtbaar_voor_user_ids: list[str] = field(default_factory=lambda: ["all"])
    actief: bool = True

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, default_id: str = "") -> Reward:
        raw = _mapping(data)
        visible = _strings(raw.get("zichtbaar_voor_user_ids")) or ["all"]
        return cls(
            reward_id=_text(raw.get("reward_id", raw.get("id", default_id))),
            titel=_text(raw.get("titel")),
            beschrijving=_text(raw.get("beschrijving")),
            icoon=_text(raw.get("icoon")),
            kosten=max(0, _integer(raw.get("kosten"))),
            zichtbaar_voor_user_ids=visible,
            actief=_boolean(raw.get("actief"), True),
        )

    def to_dict(self) -> JsonObject:
        return {
            "reward_id": self.reward_id,
            "titel": self.titel,
            "beschrijving": self.beschrijving,
            "icoon": self.icoon,
            "kosten": max(0, self.kosten),
            "zichtbaar_voor_user_ids": list(self.zichtbaar_voor_user_ids) or ["all"],
            "actief": self.actief,
        }


@dataclass(slots=True)
class RewardClaim:
    """Een momentopname van een ingewisselde beloning."""

    claim_id: str = ""
    reward_id: str = ""
    reward_titel: str = ""
    kosten: int = 0
    user_id: str = ""
    status: str = CLAIM_REQUESTED
    aangevraagd_op: str = ""
    uitgekeerd_op: str | None = None
    uitgekeerd_door_user_id: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, default_id: str = "") -> RewardClaim:
        raw = _mapping(data)
        return cls(
            claim_id=_text(raw.get("claim_id", raw.get("id", default_id))),
            reward_id=_text(raw.get("reward_id")),
            reward_titel=_text(raw.get("reward_titel")),
            kosten=max(0, _integer(raw.get("kosten"))),
            user_id=_text(raw.get("user_id")),
            status=_choice(raw.get("status"), CLAIM_STATUSES, CLAIM_REQUESTED),
            aangevraagd_op=_text(raw.get("aangevraagd_op")),
            uitgekeerd_op=_optional_text(raw.get("uitgekeerd_op")),
            uitgekeerd_door_user_id=_optional_text(raw.get("uitgekeerd_door_user_id")),
        )

    def to_dict(self) -> JsonObject:
        return {
            "claim_id": self.claim_id,
            "reward_id": self.reward_id,
            "reward_titel": self.reward_titel,
            "kosten": max(0, self.kosten),
            "user_id": self.user_id,
            "status": self.status,
            "aangevraagd_op": self.aangevraagd_op,
            "uitgekeerd_op": self.uitgekeerd_op,
            "uitgekeerd_door_user_id": self.uitgekeerd_door_user_id,
        }


@dataclass(slots=True)
class LedgerEntry:
    """Onveranderlijke puntmutatie in het gezinslogboek."""

    id: str = ""
    tijdstip: str = ""
    user_id: str = ""
    actor_user_id: str = ""
    mutatie: int = 0
    type: str = LEDGER_TASK
    omschrijving: str = ""

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, default_id: str = "") -> LedgerEntry:
        raw = _mapping(data)
        return cls(
            id=_text(raw.get("id", default_id)),
            tijdstip=_text(raw.get("tijdstip")),
            user_id=_text(raw.get("user_id")),
            actor_user_id=_text(raw.get("actor_user_id")),
            mutatie=_integer(raw.get("mutatie")),
            type=_choice(raw.get("type"), LEDGER_TYPES, LEDGER_TASK),
            omschrijving=_text(raw.get("omschrijving")),
        )

    def to_dict(self) -> JsonObject:
        return {
            "id": self.id,
            "tijdstip": self.tijdstip,
            "user_id": self.user_id,
            "actor_user_id": self.actor_user_id,
            "mutatie": self.mutatie,
            "type": self.type,
            "omschrijving": self.omschrijving,
        }


@dataclass(slots=True)
class FamilyPointsData:
    """Volledige opslaginhoud van schema versie 1."""

    members: dict[str, Member] = field(default_factory=dict)
    task_templates: dict[str, TaskTemplate] = field(default_factory=dict)
    task_instances: dict[str, TaskInstance] = field(default_factory=dict)
    rewards: dict[str, Reward] = field(default_factory=dict)
    reward_claims: dict[str, RewardClaim] = field(default_factory=dict)
    ledger: list[LedgerEntry] = field(default_factory=list)

    @classmethod
    def defaults(cls) -> FamilyPointsData:
        """Maak een lege, geldige versie-1-datastructuur."""
        return cls()

    @classmethod
    def migrate(
        cls, data: Mapping[str, Any] | None, from_version: int = 1
    ) -> JsonObject:
        """Migreer bekende oudere en gedeeltelijke opslagvormen naar versie 1."""
        raw = dict(_mapping(data))
        if not raw:
            return cls.defaults().to_dict()

        # Sommige vroege ontwikkelversies verpakte de gegevens nogmaals onder data.
        nested = raw.get("data")
        if isinstance(nested, Mapping):
            raw = dict(nested)

        aliases = {
            "gezinsleden": "members",
            "taaksjablonen": "task_templates",
            "taken": "task_instances",
            "beloningen": "rewards",
            "beloning_claims": "reward_claims",
            "logboek": "ledger",
        }
        for old_key, new_key in aliases.items():
            if new_key not in raw and old_key in raw:
                raw[new_key] = raw[old_key]

        # Het huidige schema gebruikt mappings met stabiele sleutels. Vervroegd
        # opgeslagen lijsten worden aan de hand van hun ID teruggezet.
        migrated = raw.copy()
        id_fields = {
            "members": "ha_user_id",
            "task_templates": "template_id",
            "task_instances": "instance_id",
            "rewards": "reward_id",
            "reward_claims": "claim_id",
        }
        for key in ("members", "task_templates", "task_instances", "rewards", "reward_claims"):
            if isinstance(migrated.get(key), list):
                id_key = id_fields[key]

                def stored_id(item: Mapping[str, Any]) -> str:
                    if key == "members":
                        return _text(item.get(id_key, item.get("user_id", item.get("id"))))
                    return _text(item.get(id_key, item.get("id")))

                migrated[key] = {
                    stored_id(item): item
                    for item in _collection(migrated.get(key))
                    if isinstance(item, Mapping)
                    and stored_id(item)
                }

        # from_version wordt bewust gerespecteerd in de migratie-interface;
        # versie 0 en onbekende oudere versies delen dezelfde defensieve normalisatie.
        if from_version < 1 or from_version == 1:
            return cls.from_dict(migrated).to_dict()
        return cls.from_dict(migrated).to_dict()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> FamilyPointsData:
        """Parseer en normaliseer persistente invoer zonder ongecontroleerde fouten."""
        raw = _mapping(data)

        def keyed(
            value: Any,
            id_field: str,
            factory: Any,
        ) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for item in _collection(value):
                storage_key = _text(item.get("_storage_key"))
                model = factory(item, default_id=_text(item.get(id_field), storage_key))
                model_id = _text(getattr(model, id_field), storage_key)
                if not model_id:
                    continue
                if getattr(model, id_field) != model_id:
                    setattr(model, id_field, model_id)
                result[model_id] = model
            return result

        ledger = [
            entry
            for index, raw_entry in enumerate(_collection(raw.get("ledger", [])))
            if (entry := LedgerEntry.from_dict(raw_entry, default_id=_text(raw_entry.get("id")) or str(index))).id
        ]
        return cls(
            members=keyed(raw.get("members"), "ha_user_id", Member.from_dict),
            task_templates=keyed(
                raw.get("task_templates"), "template_id", TaskTemplate.from_dict
            ),
            task_instances=keyed(
                raw.get("task_instances"), "instance_id", TaskInstance.from_dict
            ),
            rewards=keyed(raw.get("rewards"), "reward_id", Reward.from_dict),
            reward_claims=keyed(
                raw.get("reward_claims"), "claim_id", RewardClaim.from_dict
            ),
            ledger=ledger,
        )

    def to_dict(self) -> JsonObject:
        """Serialiseer naar het geldende JSON-opslagschema."""
        return {
            "members": {key: value.to_dict() for key, value in self.members.items()},
            "task_templates": {
                key: value.to_dict() for key, value in self.task_templates.items()
            },
            "task_instances": {
                key: value.to_dict() for key, value in self.task_instances.items()
            },
            "rewards": {key: value.to_dict() for key, value in self.rewards.items()},
            "reward_claims": {
                key: value.to_dict() for key, value in self.reward_claims.items()
            },
            "ledger": [entry.to_dict() for entry in self.ledger],
        }
