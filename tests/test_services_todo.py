from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from familypoints.const import ROLE_CHILD, ROLE_PARENT
from familypoints.models import Member
from familypoints.notifications import (
    ACTION_PATTERN,
    FamilyPointsServices,
    SCHEMAS,
    actionable_id,
    async_notify_task_submitted,
)
from familypoints.todo import FamilyPointsTodoList

from homeassistant.components.todo import TodoItem, TodoItemStatus


def run(coro):
    return asyncio.run(coro)


def services(hass):
    coordinator = SimpleNamespace(
        data=SimpleNamespace(
            members={
                "parent": Member("parent", "Ouder", ROLE_PARENT),
                "child": Member("child", "Kind", ROLE_CHILD),
            }
        )
    )
    return FamilyPointsServices(hass, coordinator)


def test_actionable_id_schema_and_rejection():
    assert actionable_id("APPROVE", "task_1-a") == "FP_APPROVE:task_1-a"
    assert ACTION_PATTERN.fullmatch("FP_FULFILL:claim123")
    for operation, resource in (
        ("DELETE", "task"),
        ("APPROVE", "../task"),
        ("APPROVE", "x" * 129),
        ("APPROVE", ""),
    ):
        with pytest.raises(ValueError):
            actionable_id(operation, resource)
    assert ACTION_PATTERN.fullmatch("FP_APPROVE:https/path") is None


def test_notification_action_payload_schema_and_service_validation(hass):
    handler = services(hass)
    hass.services.registered.update(
        {
            ("notify", "mobile_app_parent"): True,
            ("notify", "mobile_app_bad-hyphen"): True,
        }
    )
    actions = [
        {"action": actionable_id("APPROVE", "task1"), "title": "Goedkeuren"},
        {"action": actionable_id("REJECT", "task1"), "title": "Afwijzen"},
    ]
    run(
        handler.async_notify(
            ["notify.mobile_app_parent", "notify.mobile_app_bad-hyphen", "notify.sms"],
            "Taak klaar",
            "Klaar",
            actions=actions,
            image="/local/proof.jpg",
            tag="fp-task1",
        )
    )
    assert hass.services.calls == [
        (
            "notify",
            "mobile_app_parent",
            {
                "title": "Taak klaar",
                "message": "Klaar",
                "data": {
                    "actions": actions,
                    "image": "/local/proof.jpg",
                    "tag": "fp-task1",
                },
            },
        )
    ]


def test_task_submission_notification_uses_actionable_ids(hass):
    handler = services(hass)
    coordinator = handler.coordinator
    coordinator.hass = hass
    coordinator.familypoints_notifications = handler
    coordinator.data.members["parent"].notify_services = ["notify.mobile_app_parent"]
    coordinator.data.task_instances = {
        "task-1": SimpleNamespace(
            instance_id="task-1",
            uitgevoerd_door_user_id="child",
            titel="Opruimen",
            punten=5,
            ai_oordeel=None,
            foto_url="/local/familypoints/uploads/proof.jpg",
        )
    }
    hass.services.registered[("notify", "mobile_app_parent")] = True
    run(async_notify_task_submitted(coordinator, "task-1"))
    payload = hass.services.calls[0][2]
    assert payload["data"]["actions"] == [
        {"action": "FP_APPROVE:task-1", "title": "Goedkeuren"},
        {"action": "FP_REJECT:task-1", "title": "Afwijzen"},
    ]
    assert payload["data"]["image"] == "/local/familypoints/uploads/proof.jpg"


def test_notify_service_schema_and_mobile_action_auth_are_enforced(hass):
    handler = services(hass)
    assert set(SCHEMAS) >= {
        "taak_afmelden",
        "taak_goedkeuren",
        "taak_afkeuren",
        "punten_aanpassen",
        "beloning_inwisselen",
    }
    rejected = []

    async def method(*args, **kwargs):
        rejected.append((args, kwargs))

    handler._method = method
    event = SimpleNamespace(
        data={"action": "FP_APPROVE:task1"},
        context=SimpleNamespace(user_id="child"),
    )
    run(handler.async_action(event))
    assert not rejected
    event.context.user_id = "parent"
    run(handler.async_action(event))
    assert rejected == [(("async_approve_task", "task1", "parent"), {})]


def test_first_wins_template_schema_allows_automatic_assignment():
    payload = SCHEMAS["taak_sjabloon_opslaan"](
        {
            "titel": "Tafel afruimen",
            "punten": 5,
            "toewijzingsmodus": "wie_het_eerst_maalt",
            "herhaling": {"type": "eenmalig", "tijd": "17:00"},
        }
    )
    assert payload.get("toegewezen_user_ids", []) == []


class MemoryStore:
    def __init__(self, value=None):
        self.value = value
        self.saved = None

    async def async_load(self):
        return self.value

    async def async_save(self, value):
        self.saved = value


def test_todo_uids_are_generated_and_preserved_and_order_is_stable(hass):
    store = MemoryStore()
    todo = FamilyPointsTodoList(SimpleNamespace(), store)
    run(todo.async_create_todo_item(TodoItem(summary="Melk")))
    run(todo.async_create_todo_item(TodoItem(uid="client-id", summary="Brood")))
    first, second = todo.todo_items
    assert first.uid and second.uid
    assert first.uid != second.uid
    # HA items supplied through the entity API may arrive without a stable UID;
    # the entity must create one instead of trusting a client-controlled UID.
    assert len(second.uid) > 0
    assert second.uid != "client-id"

    run(todo.async_move_todo_item(second.uid, None))
    assert [item.summary for item in todo.todo_items] == ["Brood", "Melk"]
    run(todo.async_move_todo_item(first.uid, second.uid))
    assert [item.summary for item in todo.todo_items] == ["Brood", "Melk"]
    assert store.saved["items"][0]["uid"] == second.uid
    assert [item["uid"] for item in store.saved["items"]] == [
        item.uid for item in todo.todo_items
    ]


def test_todo_load_update_delete_and_missing_uid_errors(hass):
    store = MemoryStore(
        {
            "items": [
                {"uid": "1", "summary": "Melk", "status": "needs_action"},
                {"uid": "bad", "summary": "", "status": "needs_action"},
            ]
        }
    )
    todo = FamilyPointsTodoList(SimpleNamespace(), store)
    run(todo.async_added_to_hass())
    assert [item.uid for item in todo.todo_items] == ["1"]
    run(
        todo.async_update_todo_item(
            TodoItem(uid="1", summary="Amandelmelk", status=TodoItemStatus.COMPLETED)
        )
    )
    assert todo.todo_items[0].summary == "Amandelmelk"
    assert todo.todo_items[0].status == TodoItemStatus.COMPLETED
    with pytest.raises(ValueError, match="Onbekend"):
        run(todo.async_update_todo_item(TodoItem(uid="missing", summary="X")))
    run(todo.async_delete_todo_items(["1", "missing"]))
    assert todo.todo_items == []
