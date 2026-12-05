"""Lector del webif: bouquets, canales, secciones y grabaciones."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from kuaenigma2.config import Config
from kuaenigma2.enigma2 import Enigma2, Enigma2Error, picon_name, service_ref_ok

SERVICES = """<?xml version="1.0" encoding="UTF-8"?>
<e2servicelistrecursive>
  <e2bouquet>
    <e2servicereference>1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "userbouquet.movistar.tv" ORDER BY bouquet</e2servicereference>
    <e2servicename>Movistar+ IPLUSHD</e2servicename>
    <e2servicelist>
      <e2service><e2servicereference>1:64:0:0:0:0:0:0:0:0::----GENERALISTAS----</e2servicereference><e2servicename>----GENERALISTAS----</e2servicename></e2service>
      <e2service><e2servicereference>1:0:1:7792:424:1:C00000:0:0:0:</e2servicereference><e2servicename>CUATRO</e2servicename></e2service>
      <e2service><e2servicereference>1:64:1:0:0:0:0:0:0:0::----CINE----</e2servicereference><e2servicename>----CINE----</e2servicename></e2service>
      <e2service><e2servicereference>1:0:19:7539:426:1:C00000:0:0:0:</e2servicereference><e2servicename>M+ ESTRENOS HD</e2servicename></e2service>
    </e2servicelist>
  </e2bouquet>
  <e2bouquet>
    <e2servicereference>1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "userbouquet.tdt.tv" ORDER BY bouquet</e2servicereference>
    <e2servicename>TDT</e2servicename>
    <e2servicelist>
      <e2service><e2servicereference>1:0:1:76C2:40E:1:C00000:0:0:0:</e2servicereference><e2servicename>LA 1</e2servicename></e2service>
      <e2service><e2servicereference>1:0:1:7792:424:1:C00000:0:0:0:</e2servicereference><e2servicename>CUATRO (repetido)</e2servicename></e2service>
    </e2servicelist>
  </e2bouquet>
</e2servicelistrecursive>"""

MOVIES = """<?xml version="1.0" encoding="UTF-8"?>
<e2movielist>
  <e2movie>
    <e2servicereference>1:0:0:0:0:0:0:0:0:0:/media/hdd/movie/20261205 0127 - LA 1 - KUA_TEST.ts</e2servicereference>
    <e2title>KUA_TEST</e2title>
    <e2description>prueba</e2description>
    <e2descriptionextended>larga</e2descriptionextended>
    <e2servicename>LA 1</e2servicename>
    <e2time>1796430440</e2time>
    <e2length>0:25</e2length>
    <e2filesize>10780672</e2filesize>
    <e2filename>/media/hdd/movie/20261205 0127 - LA 1 - KUA_TEST.ts</e2filename>
  </e2movie>
  <e2locations><e2location>/media/hdd/movie/series</e2location></e2locations>
</e2movielist>"""


def _deco(monkeypatch, xml: str, expected_path: str) -> Enigma2:
    deco = Enigma2(Config(e2_host="192.168.1.50"))

    def fake(path: str, params: dict | None = None) -> ET.Element:
        assert path == expected_path, path
        return ET.fromstring(xml)

    monkeypatch.setattr(deco, "fetch_xml", fake)
    return deco


def test_channels_of_one_bouquet_use_sections(monkeypatch):
    deco = _deco(monkeypatch, SERVICES, "/web/getallservices")
    channels = deco.channels("Movistar+ IPLUSHD")
    assert [c["name"] for c in channels] == ["CUATRO", "M+ ESTRENOS HD"]
    assert [c["category"] for c in channels] == ["GENERALISTAS", "CINE"]
    assert all(c["bouquet"] == "Movistar+ IPLUSHD" for c in channels)


def test_all_bouquets_do_not_repeat_channels(monkeypatch):
    deco = _deco(monkeypatch, SERVICES, "/web/getallservices")
    channels = deco.channels("")
    refs = [c["ref"] for c in channels]
    assert len(refs) == len(set(refs))
    assert len(channels) == 3


def test_unknown_bouquet_raises(monkeypatch):
    deco = _deco(monkeypatch, SERVICES, "/web/getallservices")
    with pytest.raises(Enigma2Error):
        deco.channels("No existe")


def test_movies_and_subfolders(monkeypatch):
    deco = _deco(monkeypatch, MOVIES, "/web/movielist")
    data = deco.movies("/media/hdd/movie")
    assert data["dirs"] == ["/media/hdd/movie/series"]
    movie = data["movies"][0]
    assert movie["title"] == "KUA_TEST"
    assert movie["file"].endswith("KUA_TEST.ts")
    assert movie["length"] == "0:25"


def test_picon_name_and_ref_checks():
    assert picon_name("1:0:19:749A:41C:1:C00000:0:0:0:") == "1_0_19_749A_41C_1_C00000_0_0_0"
    assert service_ref_ok("1:0:1:7792:424:1:C00000:0:0:0:") is True
    assert service_ref_ok("1:64:0:0:0:0:0:0:0:0::----CINE----") is False


def test_about(monkeypatch):
    xml = (
        '<e2abouts><e2about><e2model>Uno4K</e2model><e2distroversion>openatv</e2distroversion>'
        "<e2imageversion>7.6.0</e2imageversion><e2webifversion>OWIF 2.4.0</e2webifversion>"
        "<e2enigmaversion>2026-09-11</e2enigmaversion><e2lanmac>00:11:22:33:44:55</e2lanmac></e2about></e2abouts>"
    )
    deco = _deco(monkeypatch, xml, "/web/about")
    info = deco.about()
    assert info["model"] == "Uno4K" and info["webif"] == "OWIF 2.4.0"


TIMERS = """<?xml version="1.0" encoding="UTF-8"?>
<e2timerlist>
  <e2timer>
    <e2servicereference>1:0:1:76C2:40E:1:C00000:0:0:0:</e2servicereference>
    <e2servicename>LA 1</e2servicename>
    <e2name>Informe semanal</e2name>
    <e2description>programa</e2description>
    <e2timebegin>1796462430</e2timebegin>
    <e2timeend>1796466030</e2timeend>
    <e2state>0</e2state>
    <e2disabled>0</e2disabled>
  </e2timer>
</e2timerlist>"""


def test_timers_are_parsed(monkeypatch):
    deco = _deco(monkeypatch, TIMERS, "/web/timerlist")
    timers = deco.timers()
    assert timers == [{
        "ref": "1:0:1:76C2:40E:1:C00000:0:0:0:",
        "name": "Informe semanal",
        "begin": 1796462430,
        "end": 1796466030,
        "state": "0",
        "disabled": False,
        "description": "programa",
    }]
