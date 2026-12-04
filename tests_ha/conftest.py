"""Integrationstests gegen ein echtes Home Assistant (pytest-homeassistant-custom-component)."""

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def clean_offline_catalog(hass):
    """Der Offline-Katalog liegt im (geteilten) Test-Config-Ordner -> vor/nach jedem Test entfernen."""
    import contextlib
    import os

    path = hass.config.path("shys_barcode_scanner_catalog.db")

    def cleanup():
        for suffix in ("", ".tmp", "-wal", "-shm", ".food.download", ".beauty.download"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(path + suffix)

    cleanup()
    yield
    cleanup()
