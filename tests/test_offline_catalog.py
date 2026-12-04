"""Offline-Katalog: SQLite-Import aus .tsv.gz, SHA256-Prüfung, atomarer Tausch, Lookup, Suche, Löschen."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import time

import aiohttp
import pytest
from aiohttp import web

from custom_components.shys_barcode_scanner.offline_catalog import (
    CatalogDatabase,
    CatalogError,
    OfflineCatalog,
    build_catalog_db,
    build_search_sql,
    iter_tsv_rows,
    normalize_categories,
)

FOOD = [
    ("4337256722261", "ja!", "Deutsche Markenbutter"),
    ("4001686009727", "Haribo", "Stars"),
    ("4000417025005", "Ritter Sport", "Nuss-Splitter"),
    ("40084060", "", "Käse Würfel"),
    ("4005808262335", "Nivea", "Creme (falsch in OFF)"),
]
BEAUTY = [
    ("4005808262335", "Nivea", "Creme"),
    ("4005900036650", "Odol-med3", "Zahnpasta Extra White"),
]
PETFOOD = [("4008429023835", "Whiskas", "Katzenfutter Huhn")]


def write_tsv(path, rows, header=True):
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        if header:
            fh.write("ean\tbrand\tname\n")
        for r in rows:
            fh.write("\t".join(r) + "\n")
    return str(path)


def test_normalize_categories():
    assert normalize_categories(["petfood", "food", "food"]) == ["food", "petfood"]
    assert normalize_categories([]) == []
    with pytest.raises(ValueError):
        normalize_categories(["food", "elektronik"])


def test_iter_tsv_rows_skips_garbage(tmp_path):
    path = tmp_path / "x.tsv.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.write("ean\tbrand\tname\n4337256722261\tja!\t  Butter   gesalzen \nkaputt\nABC\tx\ty\n4001686009727\t\t\n")
    assert list(iter_tsv_rows(str(path))) == [("4337256722261", "ja!", "Butter gesalzen")]


def test_build_lookup_search_delete(tmp_path):
    db_path = str(tmp_path / "shys_barcode_scanner_catalog.db")
    files = [
        ("beauty", write_tsv(tmp_path / "b.tsv.gz", BEAUTY)),
        ("food", write_tsv(tmp_path / "f.tsv.gz", FOOD, header=False)),
    ]
    counts = build_catalog_db(db_path, files, {"generated_at": "2026-11-27T03:00:00Z"})
    # doppelte EAN: die zuerst importierte (spezialisierte) Kategorie gewinnt
    assert counts == {"beauty": 2, "food": 4}
    assert not os.path.exists(db_path + ".tmp")
    db = CatalogDatabase(db_path)
    assert db.lookup("4005808262335") == {
        "ean": "4005808262335", "brand": "Nivea", "name": "Creme", "category": "beauty",
    }
    assert db.lookup("4001686009727")["name"] == "Stars"
    assert db.lookup("9999999999994") is None
    assert db.lookup("MY-QR") is None
    meta = db.meta()
    assert meta["generated_at"] == "2026-11-27T03:00:00Z"
    assert json.loads(meta["installed_categories"]) == ["food", "beauty"]
    assert json.loads(meta["counts_json"]) == {"beauty": 2, "food": 4}
    # Schema exakt wie geplant
    with sqlite3.connect(db_path) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(products)")]
        assert cols == ["ean", "brand", "name", "category"]
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    # Suche: Wörter, Umlaute, EAN-Präfix, Kategorie-Filter
    assert [r["ean"] for r in db.search("haribo")] == ["4001686009727"]
    assert [r["ean"] for r in db.search("ritter nuss")] == ["4000417025005"]
    assert [r["ean"] for r in db.search("käse")] == ["40084060"]
    assert [r["ean"] for r in db.search("KÄSE")] == ["40084060"]
    assert {r["ean"] for r in db.search("4005")} == {"4005808262335", "4005900036650"}
    assert [r["ean"] for r in db.search("creme", category="food")] == []
    assert [r["ean"] for r in db.search("creme", category="beauty")] == ["4005808262335"]
    assert db.search("100%_") == [] and db.search("") == []
    assert len(db.search("e", limit=2)) == 2
    st = db.status()
    assert st["installed"] and st["size_bytes"] > 0
    assert db.delete() is True
    assert db.lookup("4001686009727") is None and db.status() == {"installed": False}
    assert db.delete() is False


def test_search_sql_escapes_like():
    sql, params = build_search_sql("50%_rabatt", None, 10)
    assert "ESCAPE" in sql and params[0] == "%50\\%\\_rabatt%"
    sql, params = build_search_sql("4001", "food", 5)
    assert params == ["4001", "4001:", "food", 5]


def test_replace_is_atomic_and_reader_sees_new_data(tmp_path):
    db_path = str(tmp_path / "cat.db")
    db = CatalogDatabase(db_path)
    db.replace([("food", write_tsv(tmp_path / "f.tsv.gz", FOOD))], {"generated_at": "1"})
    assert db.lookup("4001686009727") is not None  # offene Leseverbindung
    db.replace([("petfood", write_tsv(tmp_path / "p.tsv.gz", PETFOOD))], {"generated_at": "2"})
    assert db.lookup("4001686009727") is None  # abgewählte Kategorie ist weg
    assert db.lookup("4008429023835")["category"] == "petfood"
    assert db.meta()["generated_at"] == "2"


def test_failed_build_keeps_old_db(tmp_path):
    db_path = str(tmp_path / "cat.db")
    db = CatalogDatabase(db_path)
    db.replace([("food", write_tsv(tmp_path / "f.tsv.gz", FOOD))], {"generated_at": "1"})
    broken = tmp_path / "broken.tsv.gz"
    broken.write_bytes(b"kein gzip")
    with pytest.raises(OSError):
        db.replace([("food", str(broken))], {"generated_at": "2"})
    assert not os.path.exists(db_path + ".tmp")
    assert db.lookup("4001686009727")["name"] == "Stars"
    assert db.meta()["generated_at"] == "1"


def test_lookup_is_fast(tmp_path):
    rows = [(f"40{i:010d}", "Marke", f"Produkt {i}") for i in range(50_000)]
    db = CatalogDatabase(str(tmp_path / "big.db"))
    db.replace([("food", write_tsv(tmp_path / "big.tsv.gz", rows))], {})
    db.lookup(rows[0][0])
    started = time.perf_counter()
    for ean, _b, _n in rows[:2000]:
        assert db.lookup(ean) is not None
    per_lookup_ms = (time.perf_counter() - started) * 1000 / 2000
    assert per_lookup_ms < 1.0, per_lookup_ms


# ---------------------------------------------------------------- Async + HTTP


@pytest.fixture
async def catalog_server(tmp_path):
    files = {
        "catalog-de-food.tsv.gz": (tmp_path / "srv-food.tsv.gz", FOOD),
        "catalog-de-beauty.tsv.gz": (tmp_path / "srv-beauty.tsv.gz", BEAUTY),
        "catalog-de-petfood.tsv.gz": (tmp_path / "srv-pet.tsv.gz", PETFOOD),
    }
    manifest = {
        "schema_version": 1,
        "generated_at": "2026-12-01T03:00:00Z",
        "license": "ODbL (Open Database License)",
        "attribution": "Datenquelle: Open Food Facts, Open Beauty Facts, Open Products Facts, Open Pet Food Facts (ODbL)",
        "categories": {},
    }
    blobs = {}
    for name, (path, rows) in files.items():
        write_tsv(path, rows)
        data = path.read_bytes()
        blobs[name] = data
        key = name.removeprefix("catalog-de-").removesuffix(".tsv.gz")
        manifest["categories"][key] = {
            "file": name, "count": len(rows), "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "label_de": key,
        }
    state = {"manifest": manifest, "blobs": blobs, "requests": []}

    async def handler(request):
        name = request.match_info["name"]
        state["requests"].append(name)
        if name == "catalog-de-manifest.json":
            return web.Response(body=json.dumps(state["manifest"]).encode(), content_type="application/octet-stream")
        if name in state["blobs"]:
            return web.Response(body=state["blobs"][name], content_type="application/octet-stream")
        return web.Response(status=404)

    app = web.Application()
    app.router.add_get("/dl/{name}", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    state["base_url"] = f"http://127.0.0.1:{port}/dl"
    async with aiohttp.ClientSession() as session:
        state["session"] = session
        yield state
    await runner.cleanup()


async def make_catalog(hass, tmp_path, server):
    return OfflineCatalog(
        hass, str(tmp_path / "shys_barcode_scanner_catalog.db"), server["session"], base_url=server["base_url"] + "/"
    )


async def test_async_download_status_lookup_search_delete(hass, tmp_path, catalog_server):
    cat = await make_catalog(hass, tmp_path, catalog_server)
    assert (await cat.async_status())["installed"] is False
    assert await cat.async_lookup("4001686009727") is None
    assert await cat.async_search("haribo") == []

    check = await cat.async_check_manifest()
    assert check["available"] and check["generated_at"] == "2026-12-01T03:00:00Z"
    assert [c["key"] for c in check["categories"]] == ["food", "beauty", "petfood"]
    assert check["update_available"] is False  # nichts installiert

    status = await cat.async_download_categories(["food", "beauty"])
    assert status["installed"] is True
    assert status["installed_categories"] == ["food", "beauty"]
    assert status["counts"] == {"beauty": 2, "food": 4} and status["total_count"] == 6
    assert status["generated_at"] == "2026-12-01T03:00:00Z" and status["downloaded_at"]
    assert status["size_bytes"] > 0 and "ODbL" in status["license"]
    assert "catalog-de-petfood.tsv.gz" not in catalog_server["requests"]
    assert not [p for p in os.listdir(tmp_path) if p.endswith(".download")]

    assert (await cat.async_lookup("4001686009727"))["brand"] == "Haribo"
    assert [r["ean"] for r in await cat.async_search("zahnpasta", "beauty")] == ["4005900036650"]
    with pytest.raises(ValueError):
        await cat.async_search("x", "elektronik")

    # Neuer Online-Stand -> Update verfügbar
    catalog_server["manifest"]["generated_at"] = "2027-01-01T03:00:00Z"
    assert (await cat.async_check_manifest())["update_available"] is True

    # Abwählen: nur noch petfood
    status = await cat.async_download_categories(["petfood"])
    assert status["installed_categories"] == ["petfood"] and status["total_count"] == 1
    assert await cat.async_lookup("4001686009727") is None

    assert await cat.async_delete() is True
    assert (await cat.async_status())["installed"] is False
    assert await cat.async_lookup("4008429023835") is None


async def test_download_rejects_wrong_sha256_and_keeps_old(hass, tmp_path, catalog_server):
    cat = await make_catalog(hass, tmp_path, catalog_server)
    await cat.async_download_categories(["food"])
    catalog_server["manifest"]["categories"]["beauty"]["sha256"] = "0" * 64
    with pytest.raises(CatalogError, match="SHA256"):
        await cat.async_download_categories(["food", "beauty"])
    status = await cat.async_status()
    assert status["installed_categories"] == ["food"]
    assert not [p for p in os.listdir(tmp_path) if p.endswith((".download", ".tmp"))]
    # korrupte Datei (Bytes manipuliert)
    catalog_server["manifest"]["categories"]["beauty"]["sha256"] = hashlib.sha256(
        catalog_server["blobs"]["catalog-de-beauty.tsv.gz"]
    ).hexdigest()
    catalog_server["blobs"]["catalog-de-beauty.tsv.gz"] = b"\x1f\x8b kaputt"
    with pytest.raises(CatalogError, match="SHA256"):
        await cat.async_download_categories(["beauty"])
    assert (await cat.async_lookup("4001686009727"))["name"] == "Stars"


async def test_download_errors(hass, tmp_path, catalog_server):
    cat = await make_catalog(hass, tmp_path, catalog_server)
    with pytest.raises(ValueError):
        await cat.async_download_categories([])
    with pytest.raises(ValueError):
        await cat.async_download_categories(["elektronik"])
    with pytest.raises(CatalogError, match="nicht verfügbar"):
        await cat.async_download_categories(["products"])  # nicht im Manifest
    catalog_server["manifest"]["schema_version"] = 99
    with pytest.raises(CatalogError, match="Format"):
        await cat.async_check_manifest()
    cat.set_base_url(catalog_server["base_url"] + "/fehlt")
    with pytest.raises(CatalogError, match="HTTP 404"):
        await cat.async_check_manifest()
    cat.set_base_url("http://127.0.0.1:9/dl")
    with pytest.raises(CatalogError, match="nicht erreichbar"):
        await cat.async_check_manifest()
    assert (await cat.async_status())["installed"] is False
