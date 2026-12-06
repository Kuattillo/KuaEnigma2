"""Guía Koala: mapa de referencias y XMLTV."""

from __future__ import annotations

import time

from kuaenigma2.epg import parse_channels, parse_xmltv, xmltv_ts


def _when(ts: float) -> str:
    return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(ts))


def test_xmltv_ts_zones():
    assert xmltv_ts("20261205120000 +0100") == xmltv_ts("20261205110000 +0000")
    assert xmltv_ts("20261205120000") == xmltv_ts("20261205120000 Z")


def test_parse_channels_map():
    data = b'<?xml version="1.0"?><channels><channel id="LA 1 HD">1:0:1:76C2:40E:1:C00000:0:0:0:</channel><channel id="CUATRO HD">1:0:1:7792:424:1:C00000:0:0:0:</channel></channels>'
    assert parse_channels(data) == {
        "1:0:1:76C2:40E:1:C00000:0:0:0:": "LA 1 HD",
        "1:0:1:7792:424:1:C00000:0:0:0:": "CUATRO HD",
    }


def test_parse_xmltv_keeps_what_is_not_over():
    now = 1_000_000.0
    data = (
        '\ufeff<?xml version="1.0" encoding="utf-8"?><tv>'
        '<channel id="CUATRO HD"><display-name>Cuatro HD</display-name></channel>'
        f'<programme channel="CUATRO HD" start="{_when(now - 7200)}" stop="{_when(now - 3600)}">'
        "<title>Terminado</title></programme>"
        f'<programme channel="CUATRO HD" start="{_when(now - 600)}" stop="{_when(now + 600)}">'
        "<title>Ahora</title><desc>Una descripción</desc><category>Series</category></programme>"
        f'<programme channel="CUATRO HD" start="{_when(now + 1800)}" stop="{_when(now + 3600)}">'
        "<title>Después</title></programme>"
        "</tv>"
    ).encode("utf-8")
    guide, names, shown = parse_xmltv(data, now=now)
    titles = [p[2] for p in guide["CUATRO HD"]]
    assert titles == ["Ahora", "Después"]
    assert guide["CUATRO HD"][0][3] == "Una descripción"
    assert guide["CUATRO HD"][0][4] == "Series"
    assert names["cuatro hd"] == "CUATRO HD"
    assert shown["CUATRO HD"] == "Cuatro HD"


def test_parse_xmltv_rejects_nothing_without_title():
    now = 1_000_000.0
    data = (
        f'<tv><channel id="X"/><programme channel="X" start="{_when(now)}" stop="{_when(now + 600)}">'
        "<title>   </title></programme></tv>"
    ).encode()
    guide, _names, _shown = parse_xmltv(data, now=now)
    assert guide == {}


def test_payload_multi_recorta_a_la_ventana():
    import threading

    from kuaenigma2.epg import EpgSyncer

    now = 1_000_000.0
    store = type("Store", (), {})()
    store.lock = threading.Lock()
    store.epg = {
        "A": [[now - 600, now + 600, "Ahora", "", ""], [now + 7200, now + 9000, "Lejos", "", ""]],
        "B": [[now - 7200, now - 3600, "Pasado", "", ""]],
    }
    epg = EpgSyncer.__new__(EpgSyncer)
    epg.store = store
    out = epg.payload_multi(4, now=now)
    assert list(out["channels"]) == ["A"]
    assert out["channels"]["A"][0][2] == "Ahora"
    assert out["start"] <= now <= out["end"]
