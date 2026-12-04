"""Lokale Datenbank: Persistenz, Pending, Export/Import."""

from __future__ import annotations

import pytest
from conftest import MemoryStore

from custom_components.shys_barcode_scanner.storage import BarcodeStorage, clean_code


async def test_clean_code():
    assert clean_code(" 4337256722261\r\n") == "4337256722261"
    assert clean_code("\x00ABC\x07-123\x1b") == "ABC-123"
    assert clean_code(None) == ""
    assert len(clean_code("x" * 500)) == 128


async def test_upsert_persist_and_reload(store):
    db = BarcodeStorage(store)
    await db.async_load()
    product = await db.upsert_product("4337256722261", "Butter  gesalzen", brand="ja!", source="openfoodfacts")
    assert product["name"] == "Butter gesalzen"
    assert product["scan_count"] == 0
    assert product["target_list"] is None
    for key in ("ean", "name", "brand", "source", "target_list", "scan_count", "created_at", "updated_at", "last_scanned"):
        assert key in product

    db2 = BarcodeStorage(MemoryStore(store.data))
    await db2.async_load()
    assert db2.get_product("4337256722261")["brand"] == "ja!"


async def test_upsert_removes_pending_and_keeps_counts(store):
    db = BarcodeStorage(store)
    await db.async_load()
    entry, new = await db.add_pending("4000000000000", device="barcode-scanner")
    assert new and entry["scan_count"] == 1 and entry["device"] == "barcode-scanner"
    entry, new = await db.add_pending("4000000000000")
    assert not new and entry["scan_count"] == 2
    product = await db.upsert_product("4000000000000", "Milch 1,5 %")
    assert db.list_pending() == []
    assert product["scan_count"] == 2


async def test_update_existing_keeps_created(store):
    db = BarcodeStorage(store)
    await db.async_load()
    first = await db.upsert_product("ABC", "Alt", brand="X")
    second = await db.upsert_product("ABC", "Neu", target_list="todo.drogerie")
    assert second["created_at"] == first["created_at"]
    assert second["name"] == "Neu"
    assert second["brand"] == "X"  # brand None -> unverändert
    assert second["target_list"] == "todo.drogerie"
    third = await db.upsert_product("ABC", "Neu", brand="")
    assert third["brand"] == ""


async def test_upsert_validation(store):
    db = BarcodeStorage(store)
    with pytest.raises(ValueError):
        await db.upsert_product("", "Name")
    with pytest.raises(ValueError):
        await db.upsert_product("123", "   ")


async def test_touch_delete_list(store):
    db = BarcodeStorage(store)
    await db.upsert_product("2", "banane")
    await db.upsert_product("1", "Apfel")
    await db.touch_product("1")
    await db.touch_product("1")
    assert db.get_product("1")["scan_count"] == 2
    assert db.get_product("1")["last_scanned"]
    assert [p["name"] for p in db.list_products()] == ["Apfel", "banane"]
    assert await db.delete_product("1") is True
    assert await db.delete_product("1") is False
    assert db.get_product("1") is None


async def test_pending_remove_and_order(store):
    db = BarcodeStorage(store)
    await db.add_pending("A")
    await db.add_pending("B")
    assert {p["ean"] for p in db.list_pending()} == {"A", "B"}
    assert await db.remove_pending("A")
    assert not await db.remove_pending("A")
    assert [p["ean"] for p in db.list_pending()] == ["B"]


async def test_export_import_merge(store):
    db = BarcodeStorage(store)
    await db.upsert_product("1", "Eins")
    await db.add_pending("9")
    export = db.export_dict()
    assert export["format"] == "shys_barcode_scanner"
    assert "1" in export["products"] and "9" in export["pending"]

    other = BarcodeStorage(MemoryStore())
    await other.upsert_product("2", "Zwei")
    stats = await other.import_dict(export, merge=True)
    assert stats == {"imported": 1, "skipped": 0, "total": 2}
    assert other.get_product("1")["name"] == "Eins"
    assert other.get_product("2")["name"] == "Zwei"


async def test_import_replace_and_list_format(store):
    db = BarcodeStorage(store)
    await db.upsert_product("1", "Eins")
    await db.add_pending("5")
    stats = await db.import_dict(
        {"products": [{"ean": "5", "name": "Fünf", "scan_count": 3}, {"ean": "", "name": "x"}, {"name": "ohne"}]},
        merge=False,
    )
    assert stats == {"imported": 1, "skipped": 2, "total": 1}
    assert db.get_product("1") is None
    assert db.get_product("5")["scan_count"] == 3
    assert db.pending == {}


async def test_import_merge_resolves_pending(store):
    db = BarcodeStorage(store)
    await db.add_pending("7")
    await db.import_dict({"products": {"7": {"name": "Sieben"}}}, merge=True)
    assert db.pending == {}
    assert db.get_product("7")["source"] == "import"


async def test_import_invalid(store):
    db = BarcodeStorage(store)
    with pytest.raises(ValueError):
        await db.import_dict([])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        await db.import_dict({"foo": 1})
    with pytest.raises(ValueError):
        await db.import_dict({"products": "abc"})


async def test_load_corrupt_data():
    db = BarcodeStorage(MemoryStore({"products": {"1": "kaputt", "2": {"ean": "2", "name": "ok"}}, "pending": None}))
    await db.async_load()
    assert list(db.products) == ["2"]
    assert db.pending == {}
