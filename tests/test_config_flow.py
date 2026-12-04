"""Config-/Options-Helfer: Notify-Liste, Legacy-Migration, Schema."""

from __future__ import annotations

from custom_components.shys_barcode_scanner.config_flow import (
    available_notify_services,
    build_options_schema,
    normalize_options,
    validate_notify_services,
)
from custom_components.shys_barcode_scanner.const import (
    CONF_NOTIFY_ON_SUCCESS,
    CONF_NOTIFY_ONLY_HOME,
    CONF_NOTIFY_SERVICE,
    CONF_NOTIFY_SERVICES,
    CONF_QUICK_LISTS,
    CONF_TODO_ENTITY,
    configured_notify_services,
    normalize_notify_services,
    normalize_todo_entities,
    split_notify_service,
)


def test_normalize_and_configured_notify_services():
    assert normalize_notify_services(None) == []
    assert normalize_notify_services("") == []
    assert normalize_notify_services("  ") == []
    assert normalize_notify_services(" notify.mobile_app_a ") == ["notify.mobile_app_a"]
    assert normalize_notify_services(
        [" notify.mobile_app_b ", "", "notify.mobile_app_a", "notify.mobile_app_b", "  "]
    ) == ["notify.mobile_app_b", "notify.mobile_app_a"]

    assert configured_notify_services({}) == []
    assert configured_notify_services({CONF_NOTIFY_SERVICES: []}) == []
    # Legacy-Fallback, wenn die neue Liste fehlt oder leer ist
    assert configured_notify_services({CONF_NOTIFY_SERVICE: "  notify.mobile_app_pixel_10_pro_xl "}) == [
        "notify.mobile_app_pixel_10_pro_xl"
    ]
    assert configured_notify_services({CONF_NOTIFY_SERVICES: [], CONF_NOTIFY_SERVICE: "notify.legacy"}) == [
        "notify.legacy"
    ]
    # Neue Liste hat Vorrang
    assert configured_notify_services(
        {CONF_NOTIFY_SERVICES: ["notify.a", "notify.b"], CONF_NOTIFY_SERVICE: "notify.legacy"}
    ) == ["notify.a", "notify.b"]
    assert split_notify_service("notify.mobile_app_handy") == ("notify", "mobile_app_handy")
    assert split_notify_service("mobile_app_handy") == ("notify", "mobile_app_handy")


def test_available_notify_services_order_and_hidden(hass):
    hass.services.available.update(
        {
            "notify.send_message",
            "notify.notify",
            "notify.persistent_notification",
            "notify.familie",
            "notify.mobile_app_pixel_frau",
            "notify.mobile_app_handy",
        }
    )
    options = available_notify_services(hass)
    assert options == [
        "notify.mobile_app_handy",
        "notify.mobile_app_pixel_frau",
        "notify.familie",
    ]
    # Bereits konfigurierte interne Dienste bleiben sichtbar (kein Validierungsfehler)
    options = available_notify_services(hass, ["notify.send_message", "notify.offline_phone"])
    assert options[0:2] == ["notify.mobile_app_handy", "notify.mobile_app_pixel_frau"]
    assert "notify.familie" in options
    assert "notify.send_message" in options
    assert "notify.offline_phone" in options
    assert "notify.notify" not in options
    assert "notify.persistent_notification" not in options


def test_normalize_options_migrates_legacy_notify():
    data = normalize_options(
        {
            CONF_TODO_ENTITY: "todo.shopping_list",
            CONF_NOTIFY_SERVICES: ["  notify.mobile_app_a ", "notify.mobile_app_b", ""],
            CONF_NOTIFY_SERVICE: "notify.legacy",
            CONF_NOTIFY_ONLY_HOME: "yes",
            "opengtindb_query_id": "  ",
            "user_agent": " App/1 ",
            "esphome_device_prefix": None,
        }
    )
    assert data[CONF_NOTIFY_SERVICES] == ["notify.mobile_app_a", "notify.mobile_app_b"]
    assert CONF_NOTIFY_SERVICE not in data
    assert data[CONF_NOTIFY_ONLY_HOME] is True
    assert data[CONF_NOTIFY_ON_SUCCESS] is False
    assert data[CONF_QUICK_LISTS] == []
    assert data["opengtindb_query_id"] == ""
    assert data["user_agent"] == "App/1"
    assert data["esphome_device_prefix"] == ""
    assert validate_notify_services(data[CONF_NOTIFY_SERVICES]) is True
    assert validate_notify_services(["persistent_notification.create"]) is False
    assert validate_notify_services(["notify.ok", "telegram_bot.send"]) is False


def test_build_options_schema_includes_legacy_and_boolean(hass):
    hass.services.available.add("notify.mobile_app_handy")
    schema = build_options_schema(
        {CONF_NOTIFY_SERVICE: "notify.mobile_app_offline", CONF_TODO_ENTITY: "todo.shopping_list"},
        hass,
    )
    keys = [getattr(k, "schema", k) for k in schema.schema]
    assert CONF_NOTIFY_SERVICES in keys
    assert CONF_NOTIFY_ONLY_HOME in keys
    assert CONF_NOTIFY_ON_SUCCESS in keys
    assert CONF_QUICK_LISTS in keys
    assert CONF_NOTIFY_SERVICE not in keys


def test_normalize_quick_lists_and_success_flag():
    data = normalize_options(
        {
            CONF_TODO_ENTITY: "todo.shopping_list",
            CONF_QUICK_LISTS: [" todo.drogerie ", "todo.shopping_list", "light.kueche", ""],
            CONF_NOTIFY_ON_SUCCESS: "yes",
        }
    )
    assert data[CONF_QUICK_LISTS] == ["todo.drogerie", "todo.shopping_list"]
    assert data[CONF_NOTIFY_ON_SUCCESS] is True
    assert normalize_todo_entities(["todo.a", "todo.a", "sensor.x"]) == ["todo.a"]


def test_notify_entries_grouped_not_hidden(hass):
    from custom_components.shys_barcode_scanner.config_flow import (
        notify_service_entries,
        watch_notify_services,
    )

    hass.services.available.update(
        {
            "notify.mobile_app_pixel_10_pro_xl",
            "notify.mobile_app_felix_uhr",
            "notify.mobile_app_armband",
            "notify.lg_webos_tv_uk6500lla",
            "notify.google_assistant_sdk",
            "notify.notify",
        }
    )
    hass.device_registry.add("d_phone", name="Pixel 10 Pro XL", model="Pixel 10 Pro XL", manufacturer="Google")
    hass.device_registry.add("d_watch", name="Felix Uhr", model="Fossil Gen 6", manufacturer="Fossil")
    hass.device_registry.add("d_band", name="Armband", model="XY-1", manufacturer="Acme")
    hass.entity_registry.add("binary_sensor.armband_on_body", device_id="d_band", unique_id="abc123_on_body")
    hass.entity_registry.add("sensor.pixel_battery", device_id="d_phone", unique_id="def456_battery_level")

    assert watch_notify_services(hass) == {"notify.mobile_app_felix_uhr", "notify.mobile_app_armband"}
    entries = notify_service_entries(hass)
    assert [(e["service"], e["type"], e["label"]) for e in entries] == [
        ("notify.mobile_app_pixel_10_pro_xl", "phone", "Handy · Pixel 10 Pro XL"),
        ("notify.mobile_app_armband", "watch", "Uhr · Armband"),
        ("notify.mobile_app_felix_uhr", "watch", "Uhr · Felix Uhr"),
        ("notify.google_assistant_sdk", "service", "Dienst · google assistant sdk"),
        ("notify.lg_webos_tv_uk6500lla", "service", "Dienst · lg webos tv uk6500lla"),
    ]
    # Uhren werden nicht mehr ausgeblendet
    assert "notify.mobile_app_felix_uhr" in available_notify_services(hass)
    # Ausgewählter, aktuell nicht registrierter Dienst bleibt erhalten
    extra = notify_service_entries(hass, ["notify.mobile_app_offline", "notify.familie"])
    kinds = {e["service"]: e["type"] for e in extra}
    assert kinds["notify.mobile_app_offline"] == "phone" and kinds["notify.familie"] == "service"


def test_watch_notify_services_without_registries():
    from custom_components.shys_barcode_scanner.config_flow import watch_notify_services

    assert watch_notify_services(None) == set()
