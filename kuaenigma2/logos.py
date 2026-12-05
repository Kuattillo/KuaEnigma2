"""Caché local de los picons del deco (los logos de los canales)."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

from .enigma2 import Enigma2, Enigma2Error, picon_name

log = logging.getLogger(__name__)

TTL = 7 * 24 * 3600  # el picon de un canal cambia como mucho al reescanear; una semana sobra


class LogoCache:
    """Sirve ``/picon?ref=...``: del disco si está fresco, y si no del deco (con su usuario y clave)."""

    def __init__(self, deco: Enigma2, directory: Path) -> None:
        self.deco = deco
        self.dir = directory
        self._lock = threading.Lock()

    def _file(self, ref: str) -> Path:
        return self.dir / (picon_name(ref) + ".png")

    def get(self, ref: str) -> tuple[str, bytes] | None:
        if not ref or ":" not in ref:
            return None
        path = self._file(ref)
        try:
            if path.is_file() and time.time() - path.stat().st_mtime < TTL:
                return "image/png", path.read_bytes()
        except OSError:
            pass
        with self._lock:
            try:
                body = self.deco.fetch(f"/picon/{picon_name(ref)}.png", timeout=10)
            except Enigma2Error:
                return None
            if body[:8] == b"\x89PNG\r\n\x1a\n":
                ctype = "image/png"
            elif body[:3] == b"\xff\xd8\xff":
                ctype = "image/jpeg"
            else:
                return None
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
            except OSError:
                pass
            return ctype, body

    def info(self) -> dict[str, Any]:
        try:
            return {"count": len(list(self.dir.glob("*.png")))}
        except OSError:
            return {"count": 0}
