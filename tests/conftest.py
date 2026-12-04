"""Test-Setup: HA-Attrappen + Hilfsobjekte."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ha_stubs

ha_stubs.install()


class MemoryStore:
    """Ersetzt homeassistant.helpers.storage.Store (JSON im Speicher)."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = data
        self.saves = 0

    async def async_load(self):
        import copy

        return copy.deepcopy(self.data)

    async def async_save(self, data):
        import copy
        import json

        json.dumps(data)  # muss JSON-serialisierbar sein (wie im echten Store)
        self.data = copy.deepcopy(data)
        self.saves += 1


class FakeServices:
    """Zeichnet Service-Aufrufe auf und simuliert todo-Listen."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict, dict | None]] = []
        self.todo: dict[str, list[dict[str, Any]]] = {}
        self.available: set[str] = set()
        self.fail_update = False
        self.fail_add = False
        self.fail_remove = False
        self._uid = 0

    def has_service(self, domain: str, service: str) -> bool:
        return f"{domain}.{service}" in self.available

    def async_services(self):
        result: dict[str, dict[str, object]] = {}
        for key in self.available:
            domain, _, name = key.partition(".")
            if name:
                result.setdefault(domain, {})[name] = object()
        return result

    async def async_call(self, domain, service, data=None, blocking=False, context=None,
                         target=None, return_response=False):
        from homeassistant.exceptions import HomeAssistantError

        data = data or {}
        self.calls.append((domain, service, dict(data), target))
        if domain == "todo":
            entity = (target or {}).get("entity_id")
            if entity not in self.todo:
                raise HomeAssistantError(f"Entity {entity} not found")
            items = self.todo[entity]
            if service == "get_items":
                status = data.get("status") or ["needs_action", "completed"]
                return {entity: {"items": [dict(i) for i in items if i["status"] in status]}}
            if service == "add_item":
                if self.fail_add:
                    raise HomeAssistantError("add failed")
                self._uid += 1
                items.append({"uid": str(self._uid), "summary": data["item"], "status": "needs_action"})
                return None
            if service == "update_item":
                if self.fail_update:
                    raise HomeAssistantError("Entity does not support updating items")
                for i in items:
                    if data["item"] in (i["uid"], i["summary"]):
                        i["summary"] = data.get("rename", i["summary"])
                        return None
                raise HomeAssistantError("item not found")
            if service == "remove_item":
                if self.fail_remove:
                    raise HomeAssistantError("remove failed")
                for i in list(items):
                    if data["item"] in (i["uid"], i["summary"]):
                        items.remove(i)
                        return None
                raise HomeAssistantError("item not found")
        return None

    def of(self, domain: str, service: str | None = None):
        return [c for c in self.calls if c[0] == domain and (service is None or c[1] == service)]


class FakeBus:
    def __init__(self) -> None:
        self.fired: list[tuple[str, dict]] = []
        self.listeners: dict[str, list] = {}

    def async_fire(self, event_type, data=None):
        self.fired.append((event_type, data or {}))

    def async_listen(self, event_type, listener):
        self.listeners.setdefault(event_type, []).append(listener)

        def remove():
            self.listeners[event_type].remove(listener)

        return remove



class FakeState:
    def __init__(self, entity_id, state, attributes=None) -> None:
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes or {}


class FakeStates:
    def __init__(self) -> None:
        self._data: dict[str, FakeState] = {}

    def async_set(self, entity_id, state, attributes=None) -> None:
        self._data[entity_id] = FakeState(entity_id, state, attributes)

    def get(self, entity_id):
        return self._data.get(entity_id)

    def async_all(self, domain=None):
        if not domain:
            return list(self._data.values())
        prefix = f"{domain}."
        return [s for s in self._data.values() if s.entity_id.startswith(prefix)]


class FakeEntityEntry:
    def __init__(self, entity_id, platform="mobile_app", device_id=None, unique_id=None) -> None:
        self.entity_id = entity_id
        self.unique_id = unique_id
        self.domain = entity_id.split(".", 1)[0]
        self.platform = platform
        self.device_id = device_id


class FakeEntityRegistry:
    def __init__(self) -> None:
        self.entities: dict[str, FakeEntityEntry] = {}

    def add(self, entity_id, platform="mobile_app", device_id=None, unique_id=None):
        entry = FakeEntityEntry(entity_id, platform=platform, device_id=device_id, unique_id=unique_id)
        self.entities[entity_id] = entry
        return entry


class FakeDeviceEntry:
    def __init__(self, device_id, name=None, name_by_user=None, model=None, manufacturer=None) -> None:
        self.id = device_id
        self.name = name
        self.name_by_user = name_by_user
        self.model = model
        self.manufacturer = manufacturer


class FakeDeviceRegistry:
    def __init__(self) -> None:
        self.devices: dict[str, FakeDeviceEntry] = {}

    def add(self, device_id, name=None, name_by_user=None, model=None, manufacturer=None):
        entry = FakeDeviceEntry(device_id, name=name, name_by_user=name_by_user, model=model, manufacturer=manufacturer)
        self.devices[device_id] = entry
        return entry

    def async_get(self, device_id):
        return self.devices.get(device_id)


class FakeHass:
    def __init__(self) -> None:
        self.services = FakeServices()
        self.bus = FakeBus()
        self.states = FakeStates()
        self.entity_registry = FakeEntityRegistry()
        self.device_registry = FakeDeviceRegistry()
        self.data: dict[str, Any] = {}
        self.tasks: list = []

    def async_create_task(self, coro, name=None):
        import asyncio

        task = asyncio.ensure_future(coro)
        self.tasks.append(task)
        return task

    async def async_add_executor_job(self, func, *args):
        import asyncio

        return await asyncio.get_running_loop().run_in_executor(None, func, *args)


@pytest.fixture
def hass():
    return FakeHass()


@pytest.fixture
def store():
    return MemoryStore()


class FakeResponse:
    def __init__(self, status=200, payload=None, body=None):
        self.status = status
        self._payload = payload
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self, content_type="application/json"):
        import json

        if self._payload is not None:
            return self._payload
        raw = self._body if isinstance(self._body, (bytes, str)) else b""
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return json.loads(raw)  # wirft ValueError bei kaputtem JSON, wie aiohttp

    async def read(self):
        import json

        if self._body is None:
            return json.dumps(self._payload).encode()
        return self._body if isinstance(self._body, bytes) else self._body.encode()


class FakeSession:
    """Ersetzt aiohttp.ClientSession.get mit festen Antworten je URL-Muster."""

    def __init__(self) -> None:
        self.routes: list[tuple[Any, dict]] = []
        self.requests: list[dict] = []

    def add(self, pattern, *, status=200, payload=None, body=None, exception=None):
        import re

        self.routes.append((re.compile(pattern), {"status": status, "payload": payload, "body": body, "exception": exception}))

    def get(self, url, params=None, headers=None, timeout=None):
        from urllib.parse import urlencode

        full = url + ("?" + urlencode(params) if params else "")
        self.requests.append({"url": full, "headers": headers or {}, "timeout": timeout})
        for pattern, spec in self.routes:
            if pattern.search(full):
                if spec["exception"] is not None:
                    raise spec["exception"]
                return FakeResponse(spec["status"], spec["payload"], spec["body"])
        raise AssertionError(f"Unerwartete Anfrage: {full}")


@pytest.fixture
def session():
    return FakeSession()
