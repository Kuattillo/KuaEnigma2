"""Cableado de todos los servicios y sus hilos de fondo."""

from __future__ import annotations

import threading
import time
import urllib.parse
from typing import Any

from . import __version__
from .ai import Assistant
from .config import Config
from .enigma2 import Enigma2, Enigma2Error
from .epg import EpgSyncer
from .feeds import ChannelSyncer
from .logos import LogoCache
from .net import Net
from .settings import SettingsStore
from .store import Store
from .stream import Streamer


class App:
    """Dueño de los servicios. El manejador HTTP llega a todo a través de ``server.app``."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.settings = SettingsStore(config)
        self.settings.load()  # antes que los servicios: leen la configuración al crearse
        self.stop = threading.Event()
        self.net = Net(allow_private=True)
        self._allow_deco()
        self.store = Store(config)
        self.deco = Enigma2(config)
        self.feeds = ChannelSyncer(config, self.store, self.deco)
        self.epg = EpgSyncer(config, self.store, self.net)
        self.logos = LogoCache(self.deco, config.data_dir / "picons")
        self.streamer = Streamer(config)
        self.assistant = Assistant(config, self.store)
        self._about: dict[str, Any] = {}
        # pistas de audio por canal, aprendidas del PMT la última vez que se abrió (ref -> {tracks, default, ts})
        self.track_cache: dict[str, dict[str, Any]] = {}
        # conexiones de vídeo abiertas (ref -> cierres): el botón «Parar» las cierra y el deco deja de emitir
        self.streams: dict[str, list[Any]] = {}
        self._streams_lock = threading.Lock()

    def add_stream(self, ref: str, closer: Any) -> None:
        with self._streams_lock:
            self.streams.setdefault(ref, []).append(closer)

    def drop_stream(self, ref: str, closer: Any) -> None:
        with self._streams_lock:
            current = self.streams.get(ref)
            if not current:
                return
            if closer in current:
                current.remove(closer)
            if not current:
                self.streams.pop(ref, None)

    def stop_stream(self, ref: str) -> int:
        """Cierra las conexiones de ese canal: al soltar el deco, deja de hacer stream."""
        with self._streams_lock:
            closers = self.streams.pop(ref, [])
        for closer in closers:
            try:
                closer()
            except Exception:  # noqa: BLE001 - cerrar dos veces no debe romper la petición
                pass
        return len(closers)

    def remember_tracks(self, ref: str, probe: Any) -> None:
        if probe is not None and getattr(probe, "audio_tracks", None):
            self.track_cache[ref] = {
                "tracks": [t.__dict__ for t in probe.audio_tracks],
                "default": probe.audio_default,
                "ts": time.time(),
            }

    def _allow_deco(self) -> None:
        if self.config.configured:
            self.net.allow(self.config.webif_base)
            self.net.allow(self.config.stream_base)

    def start_background(self) -> None:
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self.store.load()
        threading.Thread(target=self.feeds.run, args=(self.stop,), daemon=True, name="canales").start()
        threading.Thread(target=self.epg.run, args=(self.stop,), daemon=True, name="guia").start()

    def apply_settings(self, changed: list[str]) -> None:
        if {"e2_host", "e2_port", "e2_stream_port"} & set(changed):
            self._allow_deco()
        if {"e2_host", "e2_port", "e2_stream_port", "e2_user", "e2_password", "e2_bouquet", "update_minutes"} & set(changed):
            self.feeds.refresh_soon()
        if {"epg_enabled", "epg_hours", "epg_source", "epg_map_source"} & set(changed):
            self.epg.refresh_soon()

    def close(self) -> None:
        self.stop.set()

    # ---- respuestas
    def channels_payload(self) -> dict[str, Any]:
        store = self.store
        with store.lock:
            meta = dict(store.meta)
            channels = []
            for ch in store.channels:
                channels.append(
                    {
                        "id": ch["id"],
                        "name": ch["name"],
                        "ref": ch["ref"],
                        "kind": "tv",
                        "category": ch.get("category", ""),
                        "group": ch.get("group", ""),
                        "logo": ch.get("logo", ""),
                        "epg": store.epg_id_of(ch),
                        "web": "",
                        "sources": [{"u": "/stream?ref=" + urllib.parse.quote(ch["ref"], safe=":"), "ok": None, "f": "ts"}],
                        "ok": None,
                    }
                )
            meta["epg"] = dict(store.epg_meta)
        meta["ai"] = self.config.ai_enabled
        meta["version"] = __version__
        meta["quit"] = self.config.allow_quit
        meta["deco"] = {"host": self.config.e2_host, "bouquet": self.config.e2_bouquet, "name": self._deco_name()}
        return {"meta": meta, "channels": channels}

    def _deco_name(self) -> str:
        if not self._about:
            try:
                self._about = self.deco.about()
            except Enigma2Error:
                return ""
        return str(self._about.get("model") or "")

    def status_payload(self) -> dict[str, Any]:
        """Estado del deco: modelo, imagen, canal puesto y qué se está sirviendo."""
        out: dict[str, Any] = {"configured": self.config.configured, "host": self.config.e2_host}
        try:
            if not self._about:
                self._about = self.deco.about()
            out.update(about=self._about, ok=True)
        except Enigma2Error as exc:
            out.update(about={}, ok=False, error=str(exc))
            return out
        try:
            out["current"] = self.deco.current()
        except Enigma2Error:
            out["current"] = {"ref": "", "name": ""}
        bouquets = self.store.channels and sorted({c.get("group", "") for c in self.store.channels if c.get("group")})
        out["bouquets"] = bouquets or []
        out["epg"] = dict(self.store.epg_meta)
        return out
