"""Picnic-productzoeker voor FamilyPoints in Home Assistant; gewijzigd: 2026-11-28."""

from __future__ import annotations

import inspect
from json import JSONDecodeError
from typing import Any

from aiohttp import web
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import ROLE_PARENT


class FamilyPointsPicnicView(HomeAssistantView):
    """Shared parent and Picnic-account validation."""

    requires_auth = True

    def __init__(self, hass: HomeAssistant, coordinator: Any) -> None:
        self.hass = hass
        self.coordinator = coordinator

    async def _validate(self, request: web.Request, policy: str) -> tuple[Any, Any, dict]:
        user = request.get("hass_user")
        user_id = getattr(user, "id", None)
        member = self.coordinator.data.members.get(user_id)
        if not member or not member.actief or member.rol != ROLE_PARENT:
            raise web.HTTPForbidden(text="Alleen een actieve ouder kan Picnic-producten beheren")
        try:
            data = await request.json()
        except (JSONDecodeError, UnicodeDecodeError) as err:
            raise web.HTTPBadRequest(text="Ongeldige zoekopdracht") from err
        if not isinstance(data, dict):
            raise web.HTTPBadRequest(text="Ongeldige zoekopdracht")
        entity_id = data.get("entity_id")
        if not isinstance(entity_id, str) or not entity_id.startswith("todo."):
            raise web.HTTPBadRequest(text="Picnic-winkelwagen is vereist")
        entity = er.async_get(self.hass).async_get(entity_id)
        if not entity or entity.platform != "picnic" or not entity.config_entry_id:
            raise web.HTTPBadRequest(text="Ongeldige Picnic-winkelwagen")
        if not user.is_admin and not user.permissions.check_entity(entity_id, policy):
            raise web.HTTPForbidden(text="Geen toegang tot deze Picnic-winkelwagen")
        entry = self.hass.config_entries.async_get_entry(entity.config_entry_id)
        coordinator = getattr(entry, "runtime_data", None)
        client = getattr(coordinator, "picnic_api_client", None)
        if not entry or entry.domain != "picnic" or client is None:
            raise web.HTTPBadRequest(text="De Picnic-integratie is niet beschikbaar")
        return user, entry, data


class FamilyPointsPicnicSearchView(FamilyPointsPicnicView):
    """Search the configured Picnic account without exposing its credentials."""

    url = "/api/familypoints/picnic/search"
    name = "api:familypoints:picnic:search"

    async def post(self, request: web.Request) -> web.Response:
        _, entry, data = await self._validate(request, POLICY_READ)
        query = data.get("query")
        if not isinstance(query, str) or not query.strip() or len(query.strip()) > 200:
            raise web.HTTPBadRequest(text="Een zoekterm van 1 tot 200 tekens is vereist")
        query = query.strip()
        client = entry.runtime_data.picnic_api_client
        result = await self.hass.async_add_executor_job(client.search, query)
        products = [
            {
                "id": str(item.id),
                "name": item.name,
                "unit": item.unit_quantity,
                "price": item.display_price,
            }
            for item in result.items
            if item.id and item.name
        ]
        return web.json_response({"config_entry_id": entry.entry_id, "products": products})


class FamilyPointsPicnicApproveView(FamilyPointsPicnicView):
    """Add the selected product only for an authorized parent."""

    url = "/api/familypoints/picnic/approve"
    name = "api:familypoints:picnic:approve"

    async def post(self, request: web.Request) -> web.Response:
        user, entry, data = await self._validate(request, POLICY_CONTROL)
        product_id = data.get("product_id")
        if not isinstance(product_id, str) or not product_id.strip() or len(product_id) > 200:
            raise web.HTTPBadRequest(text="Een geldig product is vereist")
        await self.hass.services.async_call(
            "picnic",
            "add_product",
            {"config_entry_id": entry.entry_id, "product_id": product_id},
            blocking=True,
            context=Context(user_id=user.id),
        )
        return web.json_response({"added": True})


async def async_setup_picnic_endpoint(hass: HomeAssistant, coordinator: Any) -> None:
    """Register once and update the coordinator when the integration reloads."""
    views = hass.data.setdefault("familypoints_picnic", {})
    for view_type in (FamilyPointsPicnicSearchView, FamilyPointsPicnicApproveView):
        view = views.get(view_type.name)
        if isinstance(view, view_type):
            view.coordinator = coordinator
            continue
        view = view_type(hass, coordinator)
        result = hass.http.register_view(view)
        if inspect.isawaitable(result):
            await result
        views[view.name] = view
