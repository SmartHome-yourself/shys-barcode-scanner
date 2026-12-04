"""EAN-Prüfziffer und API-Kaskade mit gemockten HTTP-Antworten."""

from __future__ import annotations

import asyncio

import aiohttp
import pytest

from custom_components.shys_barcode_scanner.lookup import (
    EanLookup,
    is_valid_gtin,
    parse_eansuche,
    parse_openfoodfacts,
    parse_opengtindb,
)

EAN = "4337256722261"
OFF = r"^https://world\.openfoodfacts\.org/api/v3/product/"
EANS = r"^https://ean-suche\.net/api/produkt/"
OGTIN = r"^https://opengtindb\.org/"


@pytest.mark.parametrize(
    "code,ok",
    [
        ("4337256722261", True),   # ja! Butter (am Gerät gescannt)
        ("4000417025005", True),   # Ritter Sport
        ("40084060", True),        # EAN-8
        ("036000291452", True),    # UPC-A
        ("10036000291459", True),  # GTIN-14
        ("4337256722262", False),  # falsche Prüfziffer
        ("433725672226", False),
        ("ABCDEFGH", False),
        ("", False),
        ("４３３７２５６７２２２６１", False),  # Unicode-Ziffern
    ],
)
def test_gtin(code, ok):
    assert is_valid_gtin(code) is ok


def test_parsers():
    assert parse_openfoodfacts(
        {"status": "success", "product": {"product_name_de": "", "product_name": "Butter", "brands": "ja!, Rewe"}}
    ) == ("Butter", "ja!")
    assert parse_openfoodfacts(
        {"status": "success", "product": {"product_name_de": "Milch", "product_name": "Milk", "brands": ""}}
    ) == ("Milch", "")
    assert parse_openfoodfacts(
        {"status": "success", "product": {"generic_name": "Saft", "brands": ["A", "B"]}}
    ) == ("Saft", "A")
    assert parse_openfoodfacts({"status": "failure", "product": None}) is None
    assert parse_openfoodfacts({"status": "success", "product": {"brands": "X"}}) is None
    assert parse_openfoodfacts("kaputt") is None
    assert parse_eansuche({"found": True, "product_name": " Shampoo  500ml "}) == "Shampoo 500ml"
    assert parse_eansuche({"found": False, "product_name": "x"}) is None
    assert parse_opengtindb("error=0\n---\nname=Kurz\ndetailname=Lang\nvendor=Firma\n") == (0, "Lang", "Firma")
    assert parse_opengtindb("error=1\r\n") == (1, "", "")
    assert parse_opengtindb("error=abc") == (-1, "", "")


def make(session, **kw):
    return EanLookup(session, user_agent="Test/1.0 (test@example.com)", **kw)


def fresh():
    from conftest import FakeSession

    return FakeSession()


async def test_openfoodfacts_hit(session):
    session.add(OFF, payload={"status": "success", "product": {"product_name_de": "Butter Streichgut gesalzen", "brands": "ja!"}})
    res = await make(session).async_lookup(EAN)
    assert res.found and res.source == "openfoodfacts"
    assert (res.name, res.brand) == ("Butter Streichgut gesalzen", "ja!")
    assert len(session.requests) == 1
    req = session.requests[0]
    assert req["url"].startswith(f"https://world.openfoodfacts.org/api/v3/product/{EAN}?")
    for part in ("lc=de", "product_type=all", "fields=product_name_de,product_name,generic_name_de,generic_name,brands"):
        assert part in req["url"]
    assert req["headers"]["User-Agent"].startswith("Test/1.0")
    assert isinstance(req["timeout"], aiohttp.ClientTimeout)


async def test_off_404_then_eansuche(session):
    session.add(OFF, status=404, payload={"status": "failure"})
    session.add(EANS, payload={"found": True, "product_name": "Duschgel"})
    res = await make(session).async_lookup(EAN)
    assert res.found and res.source == "ean-suche"
    assert res.name == "Duschgel" and res.brand == ""
    assert res.attempts == {"openfoodfacts": "not_found", "ean-suche": "found"}
    assert session.requests[1]["url"] == f"https://ean-suche.net/api/produkt/{EAN}"


async def test_off_timeout_then_eansuche_429_then_opengtindb(session):
    session.add(OFF, exception=TimeoutError())
    session.add(EANS, status=429)
    session.add(OGTIN, body="error=0\n---\nname=Hammer\nvendor=Werkzeug GmbH\n".encode("latin-1"))
    res = await make(session, opengtindb_query_id="123").async_lookup(EAN)
    assert res.found and res.source == "opengtindb"
    assert (res.name, res.brand) == ("Hammer", "Werkzeug GmbH")
    assert res.attempts["openfoodfacts"].startswith("failed")
    assert res.attempts["ean-suche"] == "failed: HTTP 429"
    url = session.requests[-1]["url"]
    assert url == f"https://opengtindb.org/?ean={EAN}&cmd=query&queryid=123"


async def test_opengtindb_latin1_and_not_found():
    only = {"use_openfoodfacts": False, "use_eansuche": False, "opengtindb_query_id": "1"}
    s = fresh()
    s.add(OGTIN, body="error=0\nname=Käse\nvendor=Müller\n".encode("latin-1"))
    res = await make(s, **only).async_lookup(EAN)
    assert res.name == "Käse" and res.brand == "Müller"
    s = fresh()
    s.add(OGTIN, body=b"error=1\n")
    res = await make(s, **only).async_lookup(EAN)
    assert not res.found and res.attempts == {"opengtindb": "not_found"}
    s = fresh()
    s.add(OGTIN, body=b"error=13\n")
    res = await make(s, **only).async_lookup(EAN)
    assert not res.found and res.all_failed
    s = fresh()
    s.add(OGTIN, status=500)
    res = await make(s, **only).async_lookup(EAN)
    assert not res.found and res.all_failed


async def test_opengtindb_skipped_without_query_id(session):
    session.add(OFF, status=404)
    session.add(EANS, status=404)
    res = await make(session).async_lookup(EAN)
    assert not res.found and not res.all_failed
    assert set(res.attempts) == {"openfoodfacts", "ean-suche"}
    assert not any("opengtindb" in r["url"] for r in session.requests)


async def test_all_offline_and_bad_json():
    s = fresh()
    s.add(OFF, exception=aiohttp.ClientConnectionError("offline"))
    s.add(EANS, body="<html>kaputt</html>")
    res = await make(s).async_lookup(EAN)
    assert not res.found and res.all_failed
    assert res.attempts["ean-suche"] == "failed: invalid JSON"
    s = fresh()
    s.add(OFF, status=503)
    s.add(EANS, exception=RuntimeError("boom"))
    res = await make(s).async_lookup(EAN)
    assert not res.found and res.all_failed


async def test_off_without_name_falls_through(session):
    session.add(OFF, payload={"status": "success", "product": {"brands": "X"}})
    session.add(EANS, payload={"found": False})
    res = await make(session).async_lookup(EAN)
    assert not res.found
    assert res.attempts == {"openfoodfacts": "not_found", "ean-suche": "not_found"}


async def test_nothing_enabled(session):
    lk = make(session, use_openfoodfacts=False, use_eansuche=False)
    assert not lk.any_enabled
    res = await lk.async_lookup(EAN)
    assert not res.found and res.attempts == {} and not res.all_failed
    assert session.requests == []


async def test_real_aiohttp_against_local_server():
    """Echte aiohttp-Session gegen einen lokalen Testserver (404 / Treffer / Timeout)."""
    from aiohttp import web

    from custom_components.shys_barcode_scanner import lookup as lk

    async def off(request):
        assert "lc=de" in request.query_string
        if request.match_info["ean"] == "4000417025005":
            return web.json_response({"status": "success", "product": {"product_name": "Marzipan", "brands": "Ritter Sport"}})
        return web.json_response({"status": "failure"}, status=404)

    async def eans(request):
        await asyncio.sleep(1)
        return web.json_response({"found": True, "product_name": "zu spät"})

    app = web.Application()
    app.router.add_get("/api/v3/product/{ean}", off)
    app.router.add_get("/api/produkt/{ean}", eans)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    old = (lk.OFF_URL, lk.EANSUCHE_URL)
    lk.OFF_URL = base + "/api/v3/product/{ean}?lc=de&product_type=all"
    lk.EANSUCHE_URL = base + "/api/produkt/{ean}"
    try:
        async with aiohttp.ClientSession() as http:
            hit = await make(http).async_lookup("4000417025005")
            assert hit.found and (hit.name, hit.brand) == ("Marzipan", "Ritter Sport")
            miss = await make(http, timeout=0.2).async_lookup(EAN)
            assert not miss.found
            assert miss.attempts["openfoodfacts"] == "not_found"
            assert miss.attempts["ean-suche"].startswith("failed")
    finally:
        lk.OFF_URL, lk.EANSUCHE_URL = old
        await runner.cleanup()
