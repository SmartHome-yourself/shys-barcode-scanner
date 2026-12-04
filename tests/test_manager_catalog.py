"""Lookup-Kaskade mit Offline-Katalog: eigene DB > Offline-Katalog > Online-APIs."""

from __future__ import annotations

import gzip
from unittest.mock import AsyncMock

from conftest import MemoryStore

from custom_components.shys_barcode_scanner.const import (
    CONF_CATALOG_BASE_URL,
    CONF_TODO_ENTITY,
    CONF_USE_EANSUCHE,
    CONF_USE_OFFLINE_CATALOG,
    CONF_USE_OPENFOODFACTS,
    DEFAULT_CATALOG_BASE_URL,
)
from custom_components.shys_barcode_scanner.lookup import LookupResult
from custom_components.shys_barcode_scanner.manager import BarcodeManager
from custom_components.shys_barcode_scanner.offline_catalog import OfflineCatalog
from custom_components.shys_barcode_scanner.storage import BarcodeStorage

LIST = "todo.shopping_list"
DROGERIE = "todo.drogerie"
STARS = "4001686009727"
BUTTER = "4337256722261"


async def make(hass, tmp_path, rows=None, **config):
    hass.services.todo.setdefault(LIST, [])
    hass.services.todo.setdefault(DROGERIE, [])
    storage = BarcodeStorage(MemoryStore())
    await storage.async_load()
    catalog = OfflineCatalog(hass, str(tmp_path / "shys_barcode_scanner_catalog.db"), session=None)
    if rows is not None:
        src = tmp_path / "food.tsv.gz"
        with gzip.open(src, "wt", encoding="utf-8") as fh:
            fh.write("ean\tbrand\tname\n" + "".join("\t".join(r) + "\n" for r in rows))
        await hass.async_add_executor_job(catalog.db.replace, [("food", str(src))], {"generated_at": "x"})
    m = BarcodeManager(hass, {CONF_TODO_ENTITY: LIST, **config}, storage, session=None, catalog=catalog)
    m.lookup.async_lookup = AsyncMock(
        return_value=LookupResult(ean=BUTTER, found=True, name="Online-Name", brand="API", source="openfoodfacts")
    )
    return m


def items(hass, entity=LIST):
    return [i["summary"] for i in hass.services.todo[entity]]


async def test_offline_hit_skips_online_apis_and_learns_single_item(hass, tmp_path):
    m = await make(hass, tmp_path, rows=[(STARS, "Haribo", "Stars"), (BUTTER, "ja!", "Butter")])
    res = await m.async_handle_scan(STARS)
    assert res["status"] == "ok" and res["source"] == "offline_catalog"
    assert items(hass) == ["Haribo Stars"]
    m.lookup.async_lookup.assert_not_called()
    # nur der gescannte Artikel landet in der persönlichen DB
    assert [p["ean"] for p in m.storage.list_products()] == [STARS]
    learned = m.storage.get_product(STARS)
    assert learned["source"] == "offline_catalog" and learned["scan_count"] == 1
    assert res.get("undo_id")


async def test_own_db_wins_over_offline_catalog(hass, tmp_path):
    m = await make(hass, tmp_path, rows=[(STARS, "Haribo", "Stars")])
    await m.storage.upsert_product(STARS, "Gummibärchen für Kinder", brand="", target_list=DROGERIE)
    res = await m.async_handle_scan(STARS)
    assert res["source"] == "manual" and items(hass, DROGERIE) == ["Gummibärchen für Kinder"]
    m.lookup.async_lookup.assert_not_called()


async def test_learned_offline_item_can_be_customised(hass, tmp_path):
    m = await make(hass, tmp_path, rows=[(STARS, "Haribo", "Stars")])
    await m.async_handle_scan(STARS)
    await m.async_learn(STARS, "Fruchtgummi", brand="Haribo", target_list=DROGERIE)
    await m.async_handle_scan(STARS)
    assert items(hass, DROGERIE) == ["Haribo Fruchtgummi"]


async def test_offline_miss_falls_back_to_online(hass, tmp_path):
    m = await make(hass, tmp_path, rows=[(STARS, "Haribo", "Stars")])
    res = await m.async_handle_scan(BUTTER)
    assert res["source"] == "openfoodfacts"
    m.lookup.async_lookup.assert_awaited_once()


async def test_offline_disabled_uses_online(hass, tmp_path):
    m = await make(hass, tmp_path, rows=[(STARS, "Haribo", "Stars")], **{CONF_USE_OFFLINE_CATALOG: False})
    assert m.offline_catalog_enabled is False
    res = await m.async_handle_scan(STARS)
    assert res["source"] == "openfoodfacts"


async def test_fully_offline_without_apis(hass, tmp_path):
    m = await make(
        hass, tmp_path, rows=[(STARS, "Haribo", "Stars")],
        **{CONF_USE_OPENFOODFACTS: False, CONF_USE_EANSUCHE: False},
    )
    assert m.lookup.any_enabled is False
    assert (await m.async_handle_scan(STARS))["source"] == "offline_catalog"
    res = await m.async_handle_scan(BUTTER)
    assert res["status"] == "unknown"  # kein Treffer, keine API -> Anlern-Liste
    m.lookup.async_lookup.assert_not_called()
    assert [p["ean"] for p in m.storage.list_pending()] == [BUTTER]


async def test_no_catalog_installed_and_custom_codes(hass, tmp_path):
    m = await make(hass, tmp_path, rows=None)
    m.catalog.async_lookup = AsyncMock(wraps=m.catalog.async_lookup)
    assert (await m.async_handle_scan(BUTTER))["source"] == "openfoodfacts"
    await m.async_handle_scan("MY-QR-CODE")
    assert [c.args[0] for c in m.catalog.async_lookup.await_args_list] == [BUTTER]


async def test_catalog_error_never_breaks_scan(hass, tmp_path):
    m = await make(hass, tmp_path, rows=[(STARS, "Haribo", "Stars")])
    m.catalog.async_lookup = AsyncMock(side_effect=RuntimeError("kaputt"))
    res = await m.async_handle_scan(STARS)
    assert res["status"] == "ok" and res["source"] == "openfoodfacts"


async def test_catalog_add_to_own_db_and_list(hass, tmp_path):
    m = await make(hass, tmp_path, rows=[(STARS, "Haribo", "Stars"), (BUTTER, "ja!", "Butter")])
    res = await m.async_catalog_add(STARS)
    assert res["product"]["source"] == "offline_catalog" and "scan" not in res
    assert items(hass) == []
    res = await m.async_catalog_add(BUTTER, add_to_list=True, target_list=DROGERIE)
    assert res["scan"]["status"] == "ok" and items(hass, DROGERIE) == ["ja! Butter"]
    # eigener Name wird nicht überschrieben
    await m.async_learn(STARS, "Lieblingsgummi")
    res = await m.async_catalog_add(STARS, add_to_list=True)
    assert res["product"]["name"] == "Lieblingsgummi" and items(hass) == ["Haribo Lieblingsgummi"]
    try:
        await m.async_catalog_add("9999999999994")
    except ValueError as err:
        assert "nicht im Offline-Katalog" in str(err)
    else:
        raise AssertionError("ValueError erwartet")


async def test_catalog_base_url_follows_config(hass, tmp_path):
    m = await make(hass, tmp_path)
    assert m.catalog.base_url == DEFAULT_CATALOG_BASE_URL
    m.update_config({CONF_TODO_ENTITY: LIST, CONF_CATALOG_BASE_URL: "https://example.org/cat/"})
    assert m.catalog.base_url == "https://example.org/cat"
    assert m.get_state()["offline_catalog_enabled"] is True
