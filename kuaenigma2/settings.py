"""Ajustes de la aplicación: campos, validación y persistencia en ``settings.json``."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import (
    DEFAULT_BOUQUET,
    DEFAULT_LLM_URL,
    DEFAULT_PORT,
    DEFAULT_STREAM_PORT,
    DEFAULT_WEBIF_PORT,
    KOALA_EPG,
    KOALA_MAP,
    Config,
)

MAX_URL = 500
MAX_TEXT = 200
HOSTNAME = re.compile(r"^[A-Za-z0-9._-]{1,253}$|^\[[0-9A-Fa-f:.]{2,45}\]$")

SECTIONS = {"deco": "Deco", "video": "Imagen", "lists": "Listas y guía", "ai": "Asistente de IA"}


@dataclass(frozen=True)
class Field:
    name: str
    section: str
    kind: str  # text | int | float | bool | secret | url | choice
    default: Any
    minimum: float | None = None
    maximum: float | None = None
    max_length: int = MAX_TEXT
    affects: tuple[str, ...] = ()
    options: tuple[str, ...] = ()

    def clean(self, value: Any) -> Any:
        if self.kind == "bool":
            if isinstance(value, bool):
                return value
            raise ValueError("tiene que ser sí o no")
        if self.kind == "int":
            if isinstance(value, bool) or not isinstance(value, (int, str)):
                raise ValueError("tiene que ser un número entero")
            try:
                number = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("tiene que ser un número entero") from exc
            if self.minimum is not None and number < self.minimum:
                raise ValueError(f"el mínimo es {int(self.minimum)}")
            if self.maximum is not None and number > self.maximum:
                raise ValueError(f"el máximo es {int(self.maximum)}")
            return number
        if self.kind == "float":
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("tiene que ser un número") from exc
            if self.minimum is not None and number < self.minimum:
                raise ValueError(f"el mínimo es {self.minimum}")
            if self.maximum is not None and number > self.maximum:
                raise ValueError(f"el máximo es {self.maximum}")
            return number
        if self.kind == "choice":
            if not isinstance(value, str) or value.strip() not in self.options:
                raise ValueError("elige una de las opciones")
            return value.strip()
        if not isinstance(value, str):
            raise ValueError("tiene que ser texto")
        text = value.strip()
        if len(text) > self.max_length:
            raise ValueError(f"como mucho {self.max_length} caracteres")
        if self.kind == "url":
            if not re.match(r"^https?://[^\s]+$", text):
                raise ValueError("tiene que empezar por http:// o https://")
            return text
        if self.name == "e2_host" and text:
            if not HOSTNAME.match(text):
                raise ValueError("escribe solo la dirección o el nombre (sin http:// ni puerto)")
        if "\n" in text or "\r" in text:
            raise ValueError("no puede tener saltos de línea")
        return text


FIELDS: tuple[Field, ...] = (
    Field("e2_host", "deco", "text", "", max_length=253, affects=("deco",)),
    Field("e2_port", "deco", "int", DEFAULT_WEBIF_PORT, 1, 65535, affects=("deco",)),
    Field("e2_stream_port", "deco", "int", DEFAULT_STREAM_PORT, 1, 65535, affects=("deco",)),
    Field("e2_user", "deco", "text", "", max_length=80, affects=("deco",)),
    Field("e2_password", "deco", "secret", "", max_length=120, affects=("deco",)),
    Field("e2_bouquet", "deco", "text", DEFAULT_BOUQUET, max_length=120, affects=("deco",)),
    Field("video_deinterlace", "video", "choice", "auto",
          options=("auto", "yadif", "bwdif", "off"), affects=("video",)),
    Field("video_scaler", "video", "choice", "lanczos",
          options=("lanczos", "bicubic", "bilinear"), affects=("video",)),
    Field("update_minutes", "lists", "int", 30, 5, 1440, affects=("deco",)),
    Field("epg_enabled", "lists", "bool", True, affects=("epg",)),
    Field("epg_hours", "lists", "int", 6, 1, 72, affects=("epg",)),
    Field("epg_source", "lists", "url", KOALA_EPG, max_length=MAX_URL, affects=("epg",)),
    Field("epg_map_source", "lists", "url", KOALA_MAP, max_length=MAX_URL, affects=("epg",)),
    Field("ai_enabled", "ai", "bool", False),
    Field("llm_url", "ai", "url", DEFAULT_LLM_URL, max_length=MAX_URL),
    Field("llm_model", "ai", "text", "", max_length=120),
    Field("llm_api_key", "ai", "secret", "", max_length=400),
    Field("llm_temperature", "ai", "float", 0.2, 0, 2),
    Field("llm_max_tokens", "ai", "int", 500, 16, 8192),
    Field("llm_timeout", "ai", "float", 120.0, 5, 900),
)
BY_NAME = {f.name: f for f in FIELDS}


class SettingsStore:
    """Los ajustes viven en ``Config``; aquí se cargan, validan y guardan."""

    def __init__(self, config: Config, path: Path | None = None) -> None:
        self.config = config
        self.path = path or (config.data_dir / "settings.json")

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for name, value in data.items():
            field_ = BY_NAME.get(name)
            if field_ is None or name in self.config.locked:
                continue
            try:
                setattr(self.config, name, field_.clean(value))
            except ValueError:
                continue

    def _save(self) -> None:
        data = {f.name: getattr(self.config, f.name) for f in FIELDS if f.name not in self.config.locked}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        tmp.replace(self.path)

    def snapshot(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        fields = []
        for f in FIELDS:
            value = getattr(self.config, f.name)
            values[f.name] = "" if (f.kind == "secret" and value) else value
            fields.append(
                {
                    "name": f.name,
                    "section": f.section,
                    "type": f.kind,
                    "label": LABELS.get(f.name, f.name),
                    "hint": HINTS.get(f.name, ""),
                    "min": f.minimum,
                    "max": f.maximum,
                    "secret": f.kind == "secret",
                    "locked": f.name in self.config.locked,
                    "has_value": bool(value) if f.kind == "secret" else None,
                    "options": list(f.options),
                }
            )
        return {"fields": fields, "sections": SECTIONS, "values": values, "port": DEFAULT_PORT}

    def update(self, changes: Any) -> tuple[list[str], dict[str, str]]:
        if not isinstance(changes, dict):
            return [], {"_": "los ajustes tienen que ser un objeto"}
        cleaned: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for name, value in changes.items():
            field_ = BY_NAME.get(name)
            if field_ is None:
                continue
            if name in self.config.locked:
                errors[name] = "este ajuste lo fija el arranque"
                continue
            if field_.kind == "secret" and value == "":
                continue  # vacío en un secreto = no tocarlo
            try:
                cleaned[name] = field_.clean(value)
            except ValueError as exc:
                errors[name] = str(exc)
        if errors:
            return [], errors
        changed = []
        for name, value in cleaned.items():
            if getattr(self.config, name) != value:
                setattr(self.config, name, value)
                changed.append(name)
        if changed:
            self._save()
        return changed, {}

    def reset(self, section: str | None = None) -> list[str]:
        changed = []
        for f in FIELDS:
            if section and f.section != section:
                continue
            if f.name in self.config.locked:
                continue
            if getattr(self.config, f.name) != f.default:
                setattr(self.config, f.name, f.default)
                changed.append(f.name)
        if changed:
            self._save()
        return changed


LABELS = {
    "e2_host": "Dirección del deco",
    "e2_port": "Puerto del webif",
    "e2_stream_port": "Puerto de streaming",
    "e2_user": "Usuario del webif (opcional)",
    "e2_password": "Contraseña del webif (opcional)",
    "e2_bouquet": "Bouquet de canales",
    "video_deinterlace": "Desentrelazado (quitar las líneas en movimiento)",
    "video_scaler": "Remuestreo al escalar la imagen",
    "update_minutes": "Releer los canales cada (minutos)",
    "epg_enabled": "Descargar la guía de Koala",
    "epg_hours": "Actualizar la guía cada (horas)",
    "epg_source": "XMLTV de Koala (7 días)",
    "epg_map_source": "Mapa referencia → canal de Koala",
    "ai_enabled": "Activar el asistente de IA",
    "llm_url": "Servidor compatible con OpenAI",
    "llm_model": "Modelo",
    "llm_api_key": "Clave de API (opcional)",
    "llm_temperature": "Temperatura",
    "llm_max_tokens": "Máximo de tokens por respuesta",
    "llm_timeout": "Tiempo máximo de espera (s)",
}

HINTS = {
    "e2_host": "IP o nombre del deco en la red local. Ejemplo: 192.168.1.50",
    "e2_port": "El de OpenWebif (el mismo donde abres el deco en el navegador).",
    "e2_stream_port": "Casi siempre 8001; es el que sirve el vídeo.",
    "e2_user": "Déjalo vacío si el webif no pide usuario.",
    "e2_password": "Se guarda en tu equipo y no se vuelve a mostrar.",
    "e2_bouquet": "Nombre del bouquet del deco. Vacío = todos los bouquets, sin repetir canales.",
    "epg_source": "Guía de Movistar+ publicada por Koala, con 7 días.",
    "video_deinterlace": "Auto aplica yadif solo a los canales entrelazados (como hace VLC); Yadif y Bwdif fuerzan el filtro; Bwdif da más calidad a cambio de CPU; Desactivado deja la imagen original con sus líneas.",
    "video_scaler": "Lanczos es el más nítido; Bicúbica y Bilineal suavizan más y gastan menos CPU.",
}
