"""Self-contained Home Assistant stubs for the FamilyPoints unit tests."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import sys
import shutil
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))


def module(name: str) -> ModuleType:
    value = ModuleType(name)
    sys.modules[name] = value
    if "." in name:
        parent, child = name.rsplit(".", 1)
        setattr(sys.modules[parent], child, value)
    return value


def install_homeassistant() -> None:
    ha = module("homeassistant")
    module("homeassistant.const").Platform = SimpleNamespace(SENSOR="sensor", TODO="todo")

    config_entries = module("homeassistant.config_entries")

    class ConfigEntry:
        def __class_getitem__(cls, item: object) -> type:
            return cls

        def __init__(self, data: dict[str, Any] | None = None, options: dict[str, Any] | None = None):
            self.data = data or {}
            self.options = options or {}
            self.entry_id = "entry"
            self.runtime_data = None

        def async_on_unload(self, callback: Any) -> None:
            pass

    config_entries.ConfigEntry = ConfigEntry

    core = module("homeassistant.core")

    class HomeAssistant:
        pass

    def callback(function: Any) -> Any:
        return function

    core.HomeAssistant = HomeAssistant
    core.Context = SimpleNamespace
    core.callback = callback
    core.Event = SimpleNamespace
    core.ServiceCall = SimpleNamespace

    exceptions = module("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    class Unauthorized(HomeAssistantError):
        pass

    class ConfigEntryNotReady(HomeAssistantError):
        pass

    exceptions.HomeAssistantError = HomeAssistantError
    exceptions.Unauthorized = Unauthorized
    exceptions.ConfigEntryNotReady = ConfigEntryNotReady

    module("homeassistant.helpers")
    module("homeassistant.auth")
    module("homeassistant.auth.permissions")
    permissions_const = module("homeassistant.auth.permissions.const")
    permissions_const.POLICY_CONTROL = "control"
    permissions_const.POLICY_READ = "read"
    coordinator = module("homeassistant.helpers.update_coordinator")

    class DataUpdateCoordinator:
        def __class_getitem__(cls, item: object) -> type:
            return cls

        def __init__(self, hass: Any, logger: Any, **kwargs: Any) -> None:
            self.hass = hass
            self.data = None
            self.last_update_success = True

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

        def async_set_updated_data(self, data: Any) -> None:
            self.data = data

    coordinator.DataUpdateCoordinator = DataUpdateCoordinator

    class CoordinatorEntity:
        def __class_getitem__(cls, item: object) -> type:
            return cls

        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator

    coordinator.CoordinatorEntity = CoordinatorEntity

    util = module("homeassistant.util")
    dt = module("homeassistant.util.dt")

    def parse_datetime(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None

    def as_local(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    dt.parse_datetime = parse_datetime
    dt.as_local = as_local
    dt.now = lambda: datetime.now(timezone.utc)
    util.dt = dt

    storage = module("homeassistant.helpers.storage")

    class Store:
        def __class_getitem__(cls, item: object) -> type:
            return cls

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.value = None
            self.saved = None

        async def async_load(self) -> Any:
            return self.value

        async def async_save(self, value: Any) -> None:
            self.saved = value

    storage.Store = Store

    module("homeassistant.components")
    sensor = module("homeassistant.components.sensor")

    class SensorEntity:
        pass

    sensor.SensorEntity = SensorEntity
    http = module("homeassistant.components.http")

    class HomeAssistantView:
        pass

    http.HomeAssistantView = HomeAssistantView

    entity_platform = module("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = Any
    entity_registry = module("homeassistant.helpers.entity_registry")
    entity_registry.async_get = lambda hass: None

    todo = module("homeassistant.components.todo")

    class TodoItemStatus(str, Enum):
        NEEDS_ACTION = "needs_action"
        COMPLETED = "completed"

    @dataclass
    class TodoItem:
        summary: str | None = None
        uid: str | None = None
        status: TodoItemStatus | None = TodoItemStatus.NEEDS_ACTION
        due: Any = None
        description: str | None = None

        def __post_init__(self) -> None:
            if self.uid is None:
                self.uid = uuid4().hex

    class TodoListEntityFeature:
        CREATE_TODO_ITEM = 1
        UPDATE_TODO_ITEM = 2
        DELETE_TODO_ITEM = 4
        MOVE_TODO_ITEM = 8

    class TodoListEntity:
        async def async_added_to_hass(self) -> None:
            pass

        def async_write_ha_state(self) -> None:
            pass

    todo.TodoItem = TodoItem
    todo.TodoItemStatus = TodoItemStatus
    todo.TodoListEntity = TodoListEntity
    todo.TodoListEntityFeature = TodoListEntityFeature

    aiohttp_client = module("homeassistant.helpers.aiohttp_client")
    aiohttp_client.async_get_clientsession = lambda hass: None

    cv = module("homeassistant.helpers.config_validation")
    cv.string = lambda value: str(value)
    cv.boolean = bool
    cv.time = lambda value: value
    cv.ensure_list = lambda value: value if isinstance(value, list) else [value]
    setattr(sys.modules["homeassistant.helpers"], "config_validation", cv)


def install_voluptuous() -> None:
    vol = module("voluptuous")

    class Marker(str):
        def __new__(cls, value: str, **kwargs: Any) -> Marker:
            return str.__new__(cls, value)

        def __hash__(self) -> int:
            return hash(str(self))

        def __init__(self, value: str, **kwargs: Any) -> None:
            pass

        def __call__(self) -> Marker:
            return self

    class Required(Marker):
        pass

    class Optional(Marker):
        def __init__(self, value: str, default: Any = None, **kwargs: Any) -> None:
            self.default = default

    class Schema:
        def __init__(self, schema: Any = None):
            self.schema = schema

        def __call__(self, data: Any) -> Any:
            return data

    def validator(*args: Any, **kwargs: Any) -> Any:
        def passthrough(value: Any) -> Any:
            return value

        return passthrough

    vol.Schema = Schema
    vol.Required = Required
    vol.Optional = Optional
    vol.Any = validator
    vol.All = validator
    vol.Coerce = validator
    vol.In = validator
    vol.Range = validator
    vol.Length = validator


def install_aiohttp() -> None:
    aiohttp = module("aiohttp")

    class ClientError(Exception):
        pass

    class ClientResponseError(ClientError):
        pass

    aiohttp.ClientError = ClientError
    aiohttp.ClientResponseError = ClientResponseError
    web = module("aiohttp.web")

    class HTTPException(Exception):
        pass

    class HTTPBadRequest(HTTPException):
        def __init__(self, text: str = "", **kwargs: Any):
            super().__init__(text)

    class HTTPForbidden(HTTPException):
        def __init__(self, text: str = "", **kwargs: Any):
            super().__init__(text)

    class HTTPUnsupportedMediaType(HTTPException):
        def __init__(self, text: str = "", **kwargs: Any):
            super().__init__(text)

    class HTTPRequestEntityTooLarge(HTTPException):
        def __init__(self, max_size: int = 0, actual_size: int = 0, **kwargs: Any):
            super().__init__()
            self.max_size = max_size
            self.actual_size = actual_size

    class Request:
        pass

    class Response:
        pass

    web.HTTPException = HTTPException
    web.HTTPBadRequest = HTTPBadRequest
    web.HTTPForbidden = HTTPForbidden
    web.HTTPUnsupportedMediaType = HTTPUnsupportedMediaType
    web.HTTPRequestEntityTooLarge = HTTPRequestEntityTooLarge
    web.Request = Request
    web.Response = Response
    web.json_response = lambda value: SimpleNamespace(value=value)
    aiohttp.web = web


install_homeassistant()
install_voluptuous()
install_aiohttp()


class FakeServices:
    def __init__(self) -> None:
        self.registered: dict[tuple[str, str], Any] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def has_service(self, domain: str, service: str) -> bool:
        return (domain, service) in self.registered

    def async_register(self, domain: str, service: str, handler: Any, schema: Any = None) -> None:
        self.registered[(domain, service)] = handler

    def async_remove(self, domain: str, service: str) -> None:
        self.registered.pop((domain, service), None)

    def async_services(self) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for domain, service in self.registered:
            result.setdefault(domain, {})[service] = True
        return result

    async def async_call(self, domain: str, service: str, data: Any, **kwargs: Any) -> Any:
        self.calls.append((domain, service, dict(data)))
        return self.registered.get((domain, service))


class FakeBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []

    def async_fire(self, event: str, data: Any) -> None:
        self.events.append((event, data))


class FakeHass:
    def __init__(self, config_dir: Path):
        self.config = SimpleNamespace(config_dir=str(config_dir))
        self.services = FakeServices()
        self.bus = FakeBus()
        self.data: dict[str, Any] = {}
        self.http = SimpleNamespace(register_view=lambda view: None)
        self.tasks: list[asyncio.Task[Any]] = []

    async def async_add_executor_job(self, function: Any, *args: Any) -> Any:
        return function(*args)

    def async_create_task(self, coroutine: Any, name: str | None = None) -> asyncio.Task[Any]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            coroutine.close()
            return None
        task = asyncio.create_task(coroutine)
        self.tasks.append(task)
        return task


@pytest.fixture
def work_dir() -> Path:
    path = ROOT / ".test-runtime" / uuid4().hex
    path.mkdir(parents=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)
    try:
        path.parent.rmdir()
    except OSError:
        pass


@pytest.fixture
def hass(work_dir: Path) -> FakeHass:
    return FakeHass(work_dir)


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)
