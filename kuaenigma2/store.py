"""Estado en memoria de la aplicación y su persistencia bajo ``data/``."""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from .config import Config

log = logging.getLogger(__name__)

Programme = list  # [inicio, fin, título, descripción, categoría]


def write_json(path: Path, obj: Any, private: bool = False) -> None:
    """Escritura atómica: un fallo nunca deja un fichero a medias."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = json.dumps(obj, ensure_ascii=False)
    if private:
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class Store:
    """Canales, guía y metadatos, protegidos por un único cerrojo reentrante."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.lock = threading.RLock()
        self.meta: dict[str, Any] = {
            "updated": None,
            "checked": None,
            "error": None,
            "bouquet": config.e2_bouquet,
            "deco": "",
        }
        self.channels: list[dict[str, Any]] = []
        self.epg: dict[str, list[Programme]] = {}
        self.epg_meta: dict[str, Any] = {"checked": None, "updated": None, "error": None, "channels": 0}
        # service reference -> id de canal de la guía Koala (lo publica el propio proyecto)
        self.epg_map: dict[str, str] = {}

    # ---- vistas derivadas
    def all_channels(self) -> list[dict[str, Any]]:
        with self.lock:
            return list(self.channels)

    def find_channel(self, channel_id: str) -> dict[str, Any] | None:
        with self.lock:
            return next((c for c in self.channels if c["id"] == channel_id), None)

    def epg_id_of(self, channel: dict[str, Any]) -> str:
        return channel.get("epg") or self.epg_map.get(channel.get("ref", ""), "")

    def apply_epg_map(self) -> None:
        """Pone en cada canal su id de guía (por referencia; si no, por nombre)."""
        with self.lock:
            for channel in self.channels:
                channel["epg"] = self.epg_map.get(channel["ref"], channel.get("epg", ""))

    # ---- persistencia
    @property
    def _paths(self) -> dict[str, Path]:
        d = self.config.data_dir
        return {
            "channels": d / "channels.json",
            "epg_map": d / "epg_map.json",
            "settings": d / "settings.json",
        }

    def save_channels(self) -> None:
        with self.lock:
            write_json(self._paths["channels"], {"meta": self.meta, "channels": self.channels})

    def save_epg_map(self) -> None:
        with self.lock:
            write_json(self._paths["epg_map"], {"map": self.epg_map})

    def load(self) -> None:
        """Carga lo que dejó una ejecución anterior. Un fichero roto se ignora."""
        cached = read_json(self._paths["channels"])
        if cached:
            self.meta.update(cached.get("meta", {}))
            self.meta["bouquet"] = self.config.e2_bouquet
            self.channels = [c for c in cached.get("channels", []) if isinstance(c, dict) and c.get("id")]
        saved = read_json(self._paths["epg_map"])
        if saved and isinstance(saved.get("map"), dict):
            self.epg_map = {str(k): str(v) for k, v in saved["map"].items() if isinstance(v, str)}
        self.apply_epg_map()
