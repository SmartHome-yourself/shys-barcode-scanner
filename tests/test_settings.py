"""Einstellungen für das Panel: Lesen, Validieren, Test-Push."""

from __future__ import annotations

from conftest import MemoryStore

from custom_components.shys_barcode_scanner.config_flow import available_notify_services
from custom_components.shys_barcode_scanner.const import (
    CONF_NOTIFY_SERVICE,
    CONF_NOTIFY_SERVICES,
    CONF_TODO_ENTITY,
    DEFAULT_TODO_ENTITY,
)
from custom_components.shys_barcode_scanner.manager import BarcodeManager
from custom_components.shys_barcode_scanner.settings import (
    NOTIFY_TEST_TAG,
    build_settings_payload,
    build_test_notification,
    effective_settings,
    validate_settings,
)
from custom_components.shys_barcode_scanner.storage import BarcodeStorage

LIST = "todo.shopping_list"
DROGERIE = "todo.drogerie"


def test_effective_settings_migrates_legacy_notify_and_defaults():
    settings = effective_settings({CONF_NOTIFY_SERVICE: "  notify.mobile_app_handy "})
    assert settings[CONF_NOTIFY_SERVICES] == ["notify.mobile_app_handy"]
    assert settings[CONF_TODO_ENTITY] == DEFAULT_TODO_ENTITY
    assert settings["quick_lists"] == []
    assert settings["notify_on_success"] is False
    assert settings["notify_only_home"] is False
    assert settings["duplicate_mode"] == "increment"
    assert CONF_NOTIFY_SERVICE not in settings


def test_validate_settings_cleans_and_rejects_invalid():
    data = validate_settings(
        {
            "todo_entity": "todo.picnic",
            "quick_lists": [" todo.drogerie ", "light.kueche", "todo.drogerie"],
            "duplicate_mode": "skip",
            "name_format": "product_only",
            "notify_services": ["  notify.mobile_app_a ", "notify.mobile_app_a"],
            "notify_only_home": "yes",
            "notify_on_success": 0,
            "use_openfoodfacts": "off",
            "use_eansuche": "true",
            "opengtindb_query_id": "  42  ",
            "user_agent": " App/1 ",
            "esphome_device_prefix": " scanner ",
            CONF_NOTIFY_SERVICE: "notify.legacy",
        }
    )
    assert data["todo_entity"] == "todo.picnic"
    assert data["quick_lists"] == ["todo.drogerie"]
    assert data["duplicate_mode"] == "skip"
    assert data["notify_services"] == ["notify.mobile_app_a"]
    assert data["notify_only_home"] is True
    assert data["notify_on_success"] is False
    assert data["use_openfoodfacts"] is False
    assert data["use_eansuche"] is True
    assert data["opengtindb_query_id"] == "42"
    assert data["user_agent"] == "App/1"
    assert data["esphome_device_prefix"] == "scanner"
    assert CONF_NOTIFY_SERVICE not in data

    try:
        validate_settings({"todo_entity": "light.kueche"})
        assert False, "expected ValueError"
    except ValueError as err:
        assert "todo" in str(err).casefold()
    try:
        validate_settings({"todo_entity": LIST, "duplicate_mode": "explode"})
        assert False, "expected ValueError"
    except ValueError as err:
        assert "Duplikat" in str(err)
    try:
        validate_settings({"todo_entity": LIST, "name_format": "caps"})
        assert False, "expected ValueError"
    except ValueError as err:
        assert "Textformat" in str(err)
    try:
        validate_settings({"todo_entity": LIST, "notify_services": ["telegram.send"]})
        assert False, "expected ValueError"
    except ValueError as err:
        assert "notify." in str(err)


def test_validate_settings_keeps_current_when_partial_and_migrates_legacy():
    current = {
        CONF_TODO_ENTITY: LIST,
        "duplicate_mode": "skip",
        CONF_NOTIFY_SERVICE: "notify.mobile_app_legacy",
        "unknown_mode": "add_ean_and_pending",
    }
    data = validate_settings({"notify_on_success": True}, current)
    assert data["todo_entity"] == LIST
    assert data["duplicate_mode"] == "skip"
    assert data["unknown_mode"] == "add_ean_and_pending"
    assert data["notify_services"] == ["notify.mobile_app_legacy"]
    assert data["notify_on_success"] is True


def test_build_settings_payload_lists(hass):
    hass.states.async_set(LIST, "0", {"friendly_name": "Einkaufsliste"})
    hass.states.async_set(DROGERIE, "0", {"friendly_name": "Drogerie"})
    hass.services.available.update({"notify.mobile_app_handy", "notify.notify", "notify.familie"})
    payload = build_settings_payload(
        hass,
        {CONF_TODO_ENTITY: LIST, CONF_NOTIFY_SERVICE: "notify.mobile_app_offline"},
    )
    assert payload["settings"]["notify_services"] == ["notify.mobile_app_offline"]
    names = {item["entity_id"]: item["name"] for item in payload["available_todo_lists"]}
    assert names[LIST] == "Einkaufsliste" and names[DROGERIE] == "Drogerie"
    assert payload["available_notify_services"] == [
        "notify.mobile_app_handy",
        "notify.mobile_app_offline",
        "notify.familie",
    ]
    types = {e["service"]: e["type"] for e in payload["notify_service_entries"]}
    assert types == {
        "notify.mobile_app_handy": "phone",
        "notify.mobile_app_offline": "phone",
        "notify.familie": "service",
    }
    assert "notify.notify" not in payload["available_notify_services"]
    assert available_notify_services(hass, ["notify.mobile_app_offline"]) == payload["available_notify_services"]


def test_build_test_notification():
    payload = build_test_notification()
    assert payload["title"] == "SHYS Barcode Scanner – Test"
    assert "richtig eingerichtet" in payload["message"]
    assert payload["data"]["tag"] == NOTIFY_TEST_TAG
    assert payload["data"]["url"] == "/shys-barcode-scanner"


async def test_manager_test_push_success_and_partial_failure(hass):
    storage = BarcodeStorage(MemoryStore())
    await storage.async_load()
    manager = BarcodeManager(
        hass,
        {CONF_TODO_ENTITY: LIST, CONF_NOTIFY_SERVICES: ["notify.mobile_app_handy", "notify.mobile_app_pixel_frau"]},
        storage,
        session=None,
    )
    original = hass.services.async_call

    async def flaky(domain, service, data=None, **kw):
        if domain == "notify" and service == "mobile_app_pixel_frau":
            raise RuntimeError("offline")
        return await original(domain, service, data, **kw)

    hass.services.async_call = flaky
    result = await manager.async_test_push()
    assert result["ok"] is False
    assert result["sent"] == ["notify.mobile_app_handy"]
    assert result["errors"][0]["service"] == "notify.mobile_app_pixel_frau"
    payload = hass.services.of("notify", "mobile_app_handy")[0][2]
    assert payload["data"]["tag"] == NOTIFY_TEST_TAG
    assert payload["title"].startswith("SHYS Barcode Scanner")

    # Vor dem Speichern: explizit gewählte Dienste, ohne Anwesenheitsfilter
    hass.services.calls.clear()
    hass.services.async_call = original
    hass.states.async_set("device_tracker.handy", "not_home")
    manager.update_config({**manager.config, "notify_only_home": True})
    result = await manager.async_test_push(["notify.mobile_app_handy"])
    assert result == {"ok": True, "sent": ["notify.mobile_app_handy"], "errors": []}
    assert hass.services.of("notify", "mobile_app_handy")

    empty = await manager.async_test_push([])
    assert empty["ok"] is False and empty["reason"] == "no_services"
