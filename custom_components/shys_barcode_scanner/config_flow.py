"""Einrichtung über die UI: Schritt 1 nur Liste wählen, alles Weitere in den Optionen."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_CATALOG_BASE_URL,
    CONF_DUPLICATE_MODE,
    CONF_ESPHOME_DEVICE_PREFIX,
    CONF_NAME,
    CONF_NAME_FORMAT,
    CONF_NOTIFY_ON_SUCCESS,
    CONF_NOTIFY_ONLY_HOME,
    CONF_NOTIFY_SERVICE,
    CONF_NOTIFY_SERVICES,
    CONF_OPENGTINDB_QUERY_ID,
    CONF_QUICK_LISTS,
    CONF_TODO_ENTITY,
    CONF_UNKNOWN_MODE,
    CONF_USE_EANSUCHE,
    CONF_USE_OFFLINE_CATALOG,
    CONF_USE_OPENFOODFACTS,
    CONF_USER_AGENT,
    DEFAULT_NAME,
    DEFAULT_OPTIONS,
    DEFAULT_TODO_ENTITY,
    DOMAIN,
    DUPLICATE_MODES,
    INTERNAL_NOTIFY_SERVICES,
    NAME_FORMATS,
    UNKNOWN_MODES,
    configured_notify_services,
    normalize_notify_services,
    normalize_todo_entities,
)

TODO_SELECTOR = selector.EntitySelector(selector.EntitySelectorConfig(domain="todo"))
TODO_MULTI_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="todo", multiple=True)
)
TEXT_SELECTOR = selector.TextSelector()

TEXT_OPTION_KEYS = (
    CONF_OPENGTINDB_QUERY_ID,
    CONF_USER_AGENT,
    CONF_ESPHOME_DEVICE_PREFIX,
    CONF_CATALOG_BASE_URL,
)


def _select(options: list[str], key: str) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options, translation_key=key, mode=selector.SelectSelectorMode.DROPDOWN
        )
    )


# Sensoren, die nur die Wear-OS-App der HA Companion App anlegt (home-assistant/android, wear/)
WEAR_ONLY_SENSOR_SUFFIXES: tuple[str, ...] = ("_on_body", "_wet_mode", "_theater_mode", "_bedtime_mode")
# Fallback über Gerätemodell/-name (z. B. wenn die Wear-Sensoren deaktiviert sind)
WATCH_KEYWORDS: tuple[str, ...] = (
    "watch", "wear os", "wearos", "smartwatch", "uhr", "fossil gen", "ticwatch", "galaxy watch",
)


def _looks_like_watch_text(*texts: Any) -> bool:
    joined = " ".join(str(t) for t in texts if t).casefold()
    return any(word in joined for word in WATCH_KEYWORDS)


def _mobile_app_devices(hass: HomeAssistant | None) -> dict[str, dict[str, Any]]:
    """notify.mobile_app_<slug> -> {"name": Gerätename, "watch": bool} (best effort)."""
    if hass is None:
        return {}
    try:
        from homeassistant.helpers import device_registry as dr_mod
        from homeassistant.helpers import entity_registry as er_mod
        from homeassistant.util import slugify

        entity_reg = er_mod.async_get(hass)
        device_reg = dr_mod.async_get(hass)
    except Exception:  # noqa: BLE001 - Registries sind optional
        return {}
    if device_reg is None:
        return {}

    mobile_ids: set[str] = set()
    watch_ids: set[str] = set()
    for entry in getattr(entity_reg, "entities", {}).values() if entity_reg is not None else []:
        if (getattr(entry, "platform", "") or "") != "mobile_app":
            continue
        device_id = getattr(entry, "device_id", None)
        if not device_id:
            continue
        mobile_ids.add(device_id)
        unique_id = str(getattr(entry, "unique_id", "") or "")
        if unique_id.endswith(WEAR_ONLY_SENSOR_SUFFIXES):
            watch_ids.add(device_id)

    result: dict[str, dict[str, Any]] = {}
    for device in getattr(device_reg, "devices", {}).values():
        name = getattr(device, "name", None)
        if not name:
            continue
        device_id = getattr(device, "id", None)
        is_watch = device_id in watch_ids or _looks_like_watch_text(
            getattr(device, "model", None),
            getattr(device, "manufacturer", None),
            name,
            getattr(device, "name_by_user", None),
        )
        service = f"notify.mobile_app_{slugify(name)}"
        if device_id not in mobile_ids and not is_watch and service in result:
            continue
        result[service] = {
            "name": getattr(device, "name_by_user", None) or name,
            "watch": bool(is_watch),
        }
    return result


def watch_notify_services(hass: HomeAssistant | None) -> set[str]:
    """notify.mobile_app_*-Dienste, die zu einer Smartwatch gehören (best effort)."""
    return {svc for svc, info in _mobile_app_devices(hass).items() if info["watch"]}


NOTIFY_TYPE_PHONE = "phone"
NOTIFY_TYPE_WATCH = "watch"
NOTIFY_TYPE_SERVICE = "service"
NOTIFY_TYPE_PREFIX = {NOTIFY_TYPE_PHONE: "Handy", NOTIFY_TYPE_WATCH: "Uhr", NOTIFY_TYPE_SERVICE: "Dienst"}
_TYPE_ORDER = {NOTIFY_TYPE_PHONE: 0, NOTIFY_TYPE_WATCH: 1, NOTIFY_TYPE_SERVICE: 2}


def notify_service_entries(
    hass: HomeAssistant | None, current: list[str] | None = None
) -> list[dict[str, str]]:
    """Alle nutzbaren Notify-Dienste, gruppiert: Handys, Uhren, sonstige Dienste.

    Jeder Eintrag: {"service", "type" (phone|watch|service), "name", "label"}.
    Nichts wird ausgeblendet außer internen Systemdiensten (es sei denn, sie sind ausgewählt).
    """
    current = list(current or [])
    devices = _mobile_app_devices(hass)
    registered: dict[str, Any] = {}
    if hass is not None:
        try:
            registered = dict(hass.services.async_services().get("notify") or {})
        except Exception:  # noqa: BLE001 - Liste ist best effort
            registered = {}

    names = [n for n in registered if not (n in INTERNAL_NOTIFY_SERVICES and f"notify.{n}" not in current)]
    services = [f"notify.{n}" for n in names]
    for item in current:
        if item and item not in services:
            services.append(item)

    entries: list[dict[str, str]] = []
    for full in services:
        bare = full[7:] if full.startswith("notify.") else full
        info = devices.get(full)
        if bare.startswith("mobile_app_"):
            kind = NOTIFY_TYPE_WATCH if info and info["watch"] else NOTIFY_TYPE_PHONE
            name = info["name"] if info else bare[len("mobile_app_"):].replace("_", " ")
        else:
            kind = NOTIFY_TYPE_SERVICE
            name = bare.replace("_", " ")
        entries.append(
            {"service": full, "type": kind, "name": name, "label": f"{NOTIFY_TYPE_PREFIX[kind]} · {name}"}
        )
    entries.sort(key=lambda e: (_TYPE_ORDER[e["type"]], e["name"].casefold(), e["service"]))
    return entries


def available_notify_services(
    hass: HomeAssistant | None, current: list[str] | None = None
) -> list[str]:
    """Notify-Dienste in Gruppenreihenfolge: Handys, Uhren, sonstige Dienste. Keine Uhr wird ausgeblendet."""
    return [e["service"] for e in notify_service_entries(hass, current)]


def _notify_selector(entries: list[dict[str, str]]) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=e["service"], label=f'{e["label"]} ({e["service"]})')
                for e in entries
            ],
            multiple=True,
            custom_value=True,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def build_options_schema(
    current: dict[str, Any], hass: HomeAssistant | None = None
) -> vol.Schema:
    """Options-Schema mit aktuellen Werten als Vorbelegung."""
    values = {**DEFAULT_OPTIONS, **current}
    current_notify = configured_notify_services(values)
    schema: dict[Any, Any] = {
        vol.Required(
            CONF_TODO_ENTITY, default=values.get(CONF_TODO_ENTITY) or DEFAULT_TODO_ENTITY
        ): TODO_SELECTOR,
        vol.Optional(
            CONF_QUICK_LISTS,
            default=normalize_todo_entities(values.get(CONF_QUICK_LISTS)),
            description={"suggested_value": normalize_todo_entities(values.get(CONF_QUICK_LISTS))},
        ): TODO_MULTI_SELECTOR,
        vol.Required(CONF_DUPLICATE_MODE, default=values[CONF_DUPLICATE_MODE]): _select(
            DUPLICATE_MODES, CONF_DUPLICATE_MODE
        ),
        vol.Required(CONF_UNKNOWN_MODE, default=values[CONF_UNKNOWN_MODE]): _select(
            UNKNOWN_MODES, CONF_UNKNOWN_MODE
        ),
        vol.Required(CONF_NAME_FORMAT, default=values[CONF_NAME_FORMAT]): _select(
            NAME_FORMATS, CONF_NAME_FORMAT
        ),
        vol.Required(
            CONF_USE_OFFLINE_CATALOG, default=bool(values.get(CONF_USE_OFFLINE_CATALOG, True))
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_USE_OPENFOODFACTS, default=bool(values[CONF_USE_OPENFOODFACTS])
        ): selector.BooleanSelector(),
        vol.Required(CONF_USE_EANSUCHE, default=bool(values[CONF_USE_EANSUCHE])): selector.BooleanSelector(),
        vol.Optional(
            CONF_NOTIFY_SERVICES,
            default=current_notify,
            description={"suggested_value": current_notify},
        ): _notify_selector(notify_service_entries(hass, current_notify)),
        vol.Required(
            CONF_NOTIFY_ONLY_HOME, default=bool(values.get(CONF_NOTIFY_ONLY_HOME, False))
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_NOTIFY_ON_SUCCESS, default=bool(values.get(CONF_NOTIFY_ON_SUCCESS, False))
        ): selector.BooleanSelector(),
    }
    # Optionale Texte mit suggested_value, damit man sie auch wieder leeren kann
    for key in TEXT_OPTION_KEYS:
        schema[
            vol.Optional(key, description={"suggested_value": values.get(key) or ""})
        ] = TEXT_SELECTOR
    return vol.Schema(schema)


def normalize_options(user_input: dict[str, Any]) -> dict[str, Any]:
    """Leere Textfelder als "" speichern, Notify-Liste säubern, Legacy-Schlüssel entfernen."""
    data = dict(user_input)
    for key in TEXT_OPTION_KEYS:
        data[key] = (data.get(key) or "").strip()
    data[CONF_NOTIFY_SERVICES] = normalize_notify_services(data.get(CONF_NOTIFY_SERVICES))
    data.pop(CONF_NOTIFY_SERVICE, None)
    data[CONF_NOTIFY_ONLY_HOME] = bool(data.get(CONF_NOTIFY_ONLY_HOME, False))
    data[CONF_NOTIFY_ON_SUCCESS] = bool(data.get(CONF_NOTIFY_ON_SUCCESS, False))
    data[CONF_QUICK_LISTS] = normalize_todo_entities(data.get(CONF_QUICK_LISTS))
    data[CONF_USE_OFFLINE_CATALOG] = bool(data.get(CONF_USE_OFFLINE_CATALOG, True))
    return data


def validate_notify_services(services: list[str]) -> bool:
    """Jede Angabe muss ein notify.*-Dienst sein."""
    return all(service.startswith("notify.") for service in services)


class ShysBarcodeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtung in 10 Sekunden: Liste wählen, fertig."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        if user_input is not None:
            todo = user_input.get(CONF_TODO_ENTITY, "")
            if not str(todo).startswith("todo."):
                errors[CONF_TODO_ENTITY] = "invalid_todo"
            else:
                return self.async_create_entry(
                    title=(user_input.get(CONF_NAME) or DEFAULT_NAME).strip() or DEFAULT_NAME,
                    data={CONF_TODO_ENTITY: todo},
                    options={k: v for k, v in DEFAULT_OPTIONS.items()},
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_TODO_ENTITY, default=DEFAULT_TODO_ENTITY): TODO_SELECTOR,
                vol.Optional(CONF_NAME, default=DEFAULT_NAME): TEXT_SELECTOR,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ShysBarcodeOptionsFlow()


class ShysBarcodeOptionsFlow(OptionsFlow):
    """Alle Extras: Duplikate, unbekannte Codes, Quellen, Benachrichtigung."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        current = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}
        if user_input is not None:
            data = normalize_options(user_input)
            if not str(data.get(CONF_TODO_ENTITY, "")).startswith("todo."):
                errors[CONF_TODO_ENTITY] = "invalid_todo"
            if not validate_notify_services(data.get(CONF_NOTIFY_SERVICES, [])):
                errors[CONF_NOTIFY_SERVICES] = "invalid_notify"
            if not errors:
                return self.async_create_entry(title="", data=data)
            current = {**current, **data}
        return self.async_show_form(
            step_id="init",
            data_schema=build_options_schema(current, self.hass),
            errors=errors,
        )
