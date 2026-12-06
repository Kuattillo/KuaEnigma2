"""Guía de programación (EPG): XMLTV de Koala (Movistar+, 7 días) y su mapa de referencias."""

from __future__ import annotations

import calendar
import gzip
import io
import logging
import re
import threading
import time
import urllib.error
import xml.etree.ElementTree as ET
from typing import Any

from .config import Config
from .net import Net
from .store import Programme, Store
from .util import normalize

log = logging.getLogger(__name__)

TICK_SECONDS = 30
RETRY_SECONDS = 600
MAX_GZ = 15_000_000
MAX_XML = 80_000_000
DESCRIPTION_LIMIT = 600
XMLTV_TS = re.compile(r"(\d{14})(?:\s*(Z|[+-]\d{4}))?")


def xmltv_ts(value: str | None) -> int:
    """``"20261030065000 +0100"`` -> segundos desde 1970 (UTC). ``ValueError`` si no vale."""
    match = XMLTV_TS.match(value or "")
    if not match:
        raise ValueError("fecha XMLTV no válida")
    ts = calendar.timegm(time.strptime(match.group(1), "%Y%m%d%H%M%S"))
    zone = match.group(2)
    if zone and zone != "Z":
        sign = 1 if zone[0] == "+" else -1
        ts -= sign * (int(zone[1:3]) * 3600 + int(zone[3:5]) * 60)
    return ts


def _gunzip(body: bytes) -> bytes:
    if body[:2] != b"\x1f\x8b":
        return body
    plain = gzip.GzipFile(fileobj=io.BytesIO(body)).read(MAX_XML + 1)
    if len(plain) > MAX_XML:
        raise ValueError("la guía descomprimida es demasiado grande")
    return plain


def parse_channels(data: bytes) -> dict[str, str]:
    """El mapa ``service reference -> id de la guía`` que publica Koala."""
    root = ET.fromstring(data.lstrip(b"\xef\xbb\xbf"))  # noqa: S314 - origen fijo y tamaño acotado
    out: dict[str, str] = {}
    for channel in root.findall("channel"):
        ref = (channel.text or "").strip()
        cid = (channel.get("id") or "").strip()
        if ref and cid:
            out[ref] = cid
    return out


def parse_xmltv(data: bytes, now: float | None = None) -> tuple[dict[str, list[Programme]], dict[str, str], dict[str, str]]:
    """``(guía, nombre normalizado -> id, id -> nombre)`` de un XMLTV.

    La guía es ``{id: [[inicio, fin, título, descripción, categoría], ...]}`` sin lo que ya terminó.
    """
    now = time.time() if now is None else now
    root = ET.fromstring(data.lstrip(b"\xef\xbb\xbf"))  # noqa: S314 - origen fijo y tamaño acotado
    names: dict[str, str] = {}
    shown: dict[str, str] = {}
    for channel in root.findall("channel"):
        cid = (channel.get("id") or "").strip()
        name = (channel.findtext("display-name") or "").strip() or cid
        if cid:
            shown[cid] = name
            names.setdefault(normalize(name), cid)
            names.setdefault(normalize(cid), cid)
    out: dict[str, list[Programme]] = {}
    for programme in root.iter("programme"):
        channel = programme.get("channel")
        try:
            start, end = xmltv_ts(programme.get("start")), xmltv_ts(programme.get("stop"))
        except ValueError:
            continue
        title = (programme.findtext("title") or "").strip()
        if not channel or not title or end <= start or end <= now:
            continue
        category = (programme.findtext("category") or "").strip()
        out.setdefault(channel, []).append(
            [
                start,
                end,
                title,
                (programme.findtext("desc") or "").strip()[:DESCRIPTION_LIMIT],
                "" if category == "Desconocido" else category,
            ]
        )
    for items in out.values():
        items.sort(key=lambda p: p[0])
    return out, names, shown


class EpgSyncer:
    """Mantiene ``store.epg`` y el mapa de referencias al día."""

    def __init__(self, config: Config, store: Store, net: Net) -> None:
        self.config = config
        self.store = store
        self.net = net
        self._lock = threading.Lock()
        self._next_due = 0.0

    def _fetch(self, url: str) -> bytes:
        body, _headers = self.net.fetch_trusted(url, timeout=60, limit=MAX_GZ)
        return _gunzip(body)

    def sync_map(self) -> int:
        """Descarga el mapa referencia -> canal y lo deja en el store. Devuelve cuántas referencias tiene."""
        mapping = parse_channels(self._fetch(self.config.epg_map_source))
        with self.store.lock:
            self.store.epg_map = mapping
        self.store.save_epg_map()
        self.store.apply_epg_map()
        return len(mapping)

    def sync(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            store = self.store
            now = int(time.time())
            errors: list[str] = []
            mapped = 0
            try:
                mapped = self.sync_map()
            except Exception as exc:
                errors.append(f"mapa: {type(exc).__name__} {exc}")
            try:
                guide, names, _shown = parse_xmltv(self._fetch(self.config.epg_source))
            except Exception as exc:
                with store.lock:
                    store.epg_meta.update(checked=now, error="; ".join(errors + [f"guía: {type(exc).__name__} {exc}"]))
                return {"changed": False, "channels": len(store.epg), "error": store.epg_meta["error"]}
            with store.lock:
                # los canales sin referencia en el mapa se buscan por nombre (los que cambian de ref al reescandear)
                for channel in store.channels:
                    if channel.get("epg"):
                        continue
                    guess = names.get(normalize(channel["name"]))
                    if guess:
                        channel["epg"] = guess
                store.epg = guide
                store.epg_meta.update(
                    checked=now,
                    updated=now,
                    error="; ".join(errors) or None,
                    channels=sum(1 for c in store.channels if c.get("epg")),
                )
            store.save_channels()
            return {"changed": True, "channels": store.epg_meta["channels"], "mapped": mapped, "error": errors or None}

    def refresh_soon(self) -> None:
        self._next_due = 0.0

    def run(self, stop: threading.Event) -> None:
        while True:
            if self.config.epg_enabled and time.time() >= self._next_due:
                result = self.sync(force=self._next_due == 0.0)
                if result["error"]:
                    log.warning("guía: %s", result["error"])
                    self._next_due = time.time() + RETRY_SECONDS
                else:
                    log.info("guía: %d canales con programación", result["channels"])
                    self._next_due = time.time() + self.config.epg_hours * 3600
            if stop.wait(TICK_SECONDS):
                return

    def payload_multi(self, hours: int = 4, now: float | None = None) -> dict[str, Any]:
        """Programas de todos los canales dentro de una ventana, para la EPG múltiple."""
        now = time.time() if now is None else now
        hours = max(1, min(int(hours), 12))
        start = int(now // 1800 * 1800) - 1800
        end = start + hours * 3600
        store = self.store
        with store.lock:
            channels: dict[str, list[Programme]] = {}
            for key, programmes in store.epg.items():
                items = [p for p in programmes if p[1] > start and p[0] < end][:40]
                if items:
                    channels[key] = items
        return {"start": start, "end": end, "now": now, "channels": channels}

    def payload(self, epg_id: str = "", now: float | None = None) -> dict[str, Any]:
        """Sin id: los tres próximos programas de cada canal. Con id: la guía completa de ese canal."""
        now = time.time() if now is None else now
        store = self.store
        with store.lock:
            if epg_id:
                items = store.epg.get(epg_id, [])
                return {"id": epg_id, "programmes": [p for p in items if p[1] > now][:40]}
            upcoming: dict[str, list[Programme]] = {}
            for key, programmes in store.epg.items():
                head = [p[:3] for p in programmes if p[1] > now][:3]
                if head:
                    upcoming[key] = head
            return {
                "updated": store.epg_meta["updated"],
                "checked": store.epg_meta["checked"],
                "error": store.epg_meta["error"],
                "now": upcoming,
            }
