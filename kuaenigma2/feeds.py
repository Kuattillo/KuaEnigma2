"""Sincronización de la lista de canales con el deco Enigma2."""

from __future__ import annotations

import logging
import threading
import time
import urllib.parse
from collections.abc import Callable
from typing import Any

from .config import Config
from .enigma2 import Enigma2, Enigma2Error
from .store import Store

log = logging.getLogger(__name__)

TICK_SECONDS = 30
RETRY_SECONDS = 300


def picon_path(ref: str) -> str:
    return "/picon?ref=" + urllib.parse.quote(ref, safe=":")


class ChannelSyncer:
    """Lee los canales del bouquet configurado y los guarda; el bucle los refresca solo."""

    def __init__(self, config: Config, store: Store, deco: Enigma2) -> None:
        self.config = config
        self.store = store
        self.deco = deco
        self._lock = threading.Lock()
        self._refresh_requested = False

    def sync(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            store = self.store
            if not self.config.configured:
                raise Enigma2Error("falta la dirección del deco (Ajustes ▸ Deco)")
            now = int(time.time())
            try:
                raw = self.deco.channels(self.config.e2_bouquet)
            except Enigma2Error as exc:
                with store.lock:
                    store.meta["checked"] = now
                    store.meta["error"] = str(exc)
                store.save_channels()
                raise
            channels = []
            for item in raw:
                ref = item["ref"]
                channels.append(
                    {
                        "id": ref,
                        "name": item["name"],
                        "ref": ref,
                        "kind": "tv",
                        "category": item["category"],
                        "group": item["bouquet"],
                        "logo": picon_path(ref),
                        "sources": [self.deco.stream_url(ref)],
                        "fmts": ["ts"],
                        "epg": store.epg_map.get(ref, ""),
                        "web": "",
                    }
                )
            with store.lock:
                changed = [(c["id"], c["name"], c["category"]) for c in channels] != [
                    (c["id"], c["name"], c.get("category")) for c in store.channels
                ]
                store.channels = channels
                store.meta.update(
                    checked=now,
                    error=None,
                    bouquet=self.config.e2_bouquet,
                    deco=self.config.e2_host,
                )
                if changed or not store.meta.get("updated"):
                    store.meta["updated"] = now
            store.save_channels()
            return {"changed": changed, "count": len(channels)}

    def refresh_soon(self) -> None:
        self._refresh_requested = True

    def run(self, stop: threading.Event, on_synced: Callable[[], None] | None = None) -> None:
        """Bucle de fondo: refresca cada ``update_minutes`` (se relee en cada vuelta)."""
        last = float(self.store.meta.get("checked") or 0) if self.store.channels else 0.0
        retry_at = 0.0
        while True:
            now = time.time()
            forced = self._refresh_requested
            if self.config.configured and (forced or now >= (retry_at or last + self.config.update_seconds)):
                self._refresh_requested = False
                try:
                    result = self.sync(force=forced)
                    log.info("canales %s: %d", "actualizados" if result["changed"] else "al día", result["count"])
                    last, retry_at = now, 0.0
                    if on_synced:
                        on_synced()
                except Exception as exc:
                    log.warning("no se pudo leer la lista del deco: %s", exc)
                    retry_at = now + min(self.config.update_seconds, RETRY_SECONDS)
            if stop.wait(TICK_SECONDS):
                return
