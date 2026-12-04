"""Minimale Home-Assistant-Attrappen, damit die Tests ohne HA-Installation laufen.

Wird nur installiert, wenn das echte Paket `homeassistant` NICHT importierbar ist.
"""

from __future__ import annotations

import enum
import sys
import types
from typing import Any
from unittest.mock import MagicMock


class _AutoModule(types.ModuleType):
    """Modul, das unbekannte Attribute als MagicMock liefert."""

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        value = MagicMock(name=f"{self.__name__}.{name}")
        setattr(self, name, value)
        return value


def _mod(name: str) -> _AutoModule:
    module = _AutoModule(name)
    sys.modules[name] = module
    parent, _, child = name.rpartition(".")
    if parent and parent in sys.modules:
        setattr(sys.modules[parent], child, module)
    return module


def install() -> None:
    try:
        import homeassistant  # noqa: F401
    except ImportError:
        pass
    else:
        return

    for name in (
        "homeassistant",
        "homeassistant.components",
        "homeassistant.components.frontend",
        "homeassistant.components.panel_custom",
        "homeassistant.components.http",
        "homeassistant.components.websocket_api",
        "homeassistant.components.sensor",
        "homeassistant.helpers",
        "homeassistant.helpers.config_validation",
        "homeassistant.helpers.selector",
        "homeassistant.helpers.typing",
        "homeassistant.helpers.device_registry",
        "homeassistant.helpers.entity_registry",
        "homeassistant.helpers.entity_platform",
        "homeassistant.helpers.dispatcher",
        "homeassistant.helpers.storage",
        "homeassistant.helpers.aiohttp_client",
        "homeassistant.util",
        "homeassistant.core",
        "homeassistant.const",
        "homeassistant.exceptions",
        "homeassistant.config_entries",
    ):
        _mod(name)

    core = sys.modules["homeassistant.core"]

    def callback(func):
        return func

    class SupportsResponse(enum.StrEnum):
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    class Event:
        def __init__(self, event_type: str, data: dict | None = None) -> None:
            self.event_type = event_type
            self.data = data or {}

    core.callback = callback
    core.SupportsResponse = SupportsResponse
    core.Event = Event
    core.HomeAssistant = object
    core.ServiceCall = object
    core.ServiceResponse = dict

    exc = sys.modules["homeassistant.exceptions"]

    class HomeAssistantError(Exception):
        pass

    class ServiceValidationError(HomeAssistantError):
        pass

    class ServiceNotFound(HomeAssistantError):
        pass

    exc.HomeAssistantError = HomeAssistantError
    exc.ServiceValidationError = ServiceValidationError
    exc.ServiceNotFound = ServiceNotFound

    dispatcher = sys.modules["homeassistant.helpers.dispatcher"]
    dispatcher.SENT = []
    dispatcher.async_dispatcher_send = lambda hass, signal, *args: dispatcher.SENT.append(signal)
    dispatcher.async_dispatcher_connect = lambda hass, signal, target: (lambda: None)

    const = sys.modules["homeassistant.const"]

    class Platform(enum.StrEnum):
        SENSOR = "sensor"

    const.Platform = Platform

    ce = sys.modules["homeassistant.config_entries"]

    class ConfigFlow:
        def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls.DOMAIN = domain

    class OptionsFlow:
        pass

    ce.ConfigFlow = ConfigFlow
    ce.OptionsFlow = OptionsFlow
    ce.ConfigEntry = object
    ce.ConfigFlowResult = dict

    sensor = sys.modules["homeassistant.components.sensor"]

    class SensorEntity:
        entity_id: str | None = None

    class SensorStateClass(enum.StrEnum):
        MEASUREMENT = "measurement"

    sensor.SensorEntity = SensorEntity
    sensor.SensorStateClass = SensorStateClass

    ws = sys.modules["homeassistant.components.websocket_api"]
    ws.websocket_command = lambda schema: (lambda f: f)
    ws.async_response = lambda f: f
    ws.require_admin = lambda f: f
    ws.ActiveConnection = object

    import re
    import unicodedata

    def slugify(text: str | None, *, separator: str = "_") -> str:
        if not text:
            return ""
        value = unicodedata.normalize("NFKD", str(text))
        value = value.encode("ascii", "ignore").decode("ascii")
        value = value.lower()
        value = re.sub(r"[^a-z0-9]+", separator, value).strip(separator)
        return value

    sys.modules["homeassistant.util"].slugify = slugify
    sys.modules["homeassistant.helpers.entity_registry"].async_get = (
        lambda hass: getattr(hass, "entity_registry", None)
    )
    sys.modules["homeassistant.helpers.device_registry"].async_get = (
        lambda hass: getattr(hass, "device_registry", None)
    )
