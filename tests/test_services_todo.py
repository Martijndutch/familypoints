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

def test_reactivate_service_requires_parent_and_forwards_task(hass):
    handler = services(hass)
    calls = []

    async def reactivate(instance_id, user_id):
        calls.append((instance_id, user_id))

    handler.coordinator.async_reactivate_task = reactivate
    data = SCHEMAS["taak_opnieuw_activeren"]({"instance_id": "task-1"})
    call = SimpleNamespace(data=data, context=SimpleNamespace(user_id="child"))
    with pytest.raises(Exception, match="Alleen een ouder"):
        run(handler.handle("taak_opnieuw_activeren", call))
    assert calls == []
    call.context.user_id = "parent"
    run(handler.handle("taak_opnieuw_activeren", call))
    assert calls == [("task-1", "parent")]

def test_picnic_search_requires_parent_and_returns_multiple_products(hass, monkeypatch):
    from familypoints.picnic import FamilyPointsPicnicApproveView, FamilyPointsPicnicSearchView
    from homeassistant.helpers import entity_registry

    handler = services(hass)
    calls = []
    client = SimpleNamespace(
        search=lambda term: (
            calls.append(term)
            or SimpleNamespace(items=[
                SimpleNamespace(id="p1", name="Melk 1L", unit_quantity="1 liter", display_price=129),
                SimpleNamespace(id="p2", name="Melk 2L", unit_quantity="2 liter", display_price=219),
            ])
        )
    )
    entry = SimpleNamespace(
        domain="picnic", entry_id="picnic-wen",
        runtime_data=SimpleNamespace(picnic_api_client=client),
    )
    hass.config_entries = SimpleNamespace(async_get_entry=lambda entry_id: entry if entry_id == entry.entry_id else None)
    monkeypatch.setattr(
        entity_registry, "async_get",
        lambda hass: SimpleNamespace(async_get=lambda entity_id: SimpleNamespace(
            platform="picnic", config_entry_id="picnic-wen"
        ) if entity_id == "todo.picnicwen_winkelwagen" else None),
    )
    view = FamilyPointsPicnicSearchView(hass, handler.coordinator)

    class Request(dict):
        async def json(self):
            return self["data"]

    request = Request(
        hass_user=SimpleNamespace(id="child", is_admin=False, permissions=SimpleNamespace(check_entity=lambda entity, policy: False)),
        data={"entity_id": "todo.picnicwen_winkelwagen", "query": "melk", "product_id": "p2"},
    )
    with pytest.raises(Exception, match="ouder"):
        run(view.post(request))
    assert calls == []
    request["hass_user"].id = "parent"
    with pytest.raises(Exception, match="Geen toegang"):
        run(view.post(request))
    request["hass_user"].permissions.check_entity = lambda entity, policy: policy == "read"
    result = run(view.post(request)).value
    assert calls == ["melk"]
    assert result == {
        "config_entry_id": "picnic-wen",
        "products": [
            {"id": "p1", "name": "Melk 1L", "unit": "1 liter", "price": 129},
            {"id": "p2", "name": "Melk 2L", "unit": "2 liter", "price": 219},
        ],
    }
    assert hass.services.calls == []
    client.search = lambda term: SimpleNamespace(items=[])
    assert run(view.post(request)).value["products"] == []
    approve = FamilyPointsPicnicApproveView(hass, handler.coordinator)
    with pytest.raises(Exception, match="Geen toegang"):
        run(approve.post(request))
    handler.coordinator.data.members["parent"].actief = False
    with pytest.raises(Exception, match="ouder"):
        run(approve.post(request))
    handler.coordinator.data.members["parent"].actief = True
    request["hass_user"].permissions.check_entity = lambda entity, policy: True
    assert run(approve.post(request)).value == {"added": True}
    assert hass.services.calls == [
        ("picnic", "add_product", {"config_entry_id": "picnic-wen", "product_id": "p2"})
    ]
    request["data"]["entity_id"] = "todo.andere_lijst"
    with pytest.raises(Exception, match="Ongeldige Picnic"):
        run(approve.post(request))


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
