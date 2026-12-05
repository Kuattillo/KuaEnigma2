"""Configuración de ejecución: valores por defecto, rutas y el contenedor :class:`Config`."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .paths import default_data_dir

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent

DEFAULT_PORT = 8789
DEFAULT_WEBIF_PORT = 888
DEFAULT_STREAM_PORT = 8001  # el decodificador del deco; 8002 (transtreamproxy) queda de reserva
DEFAULT_BOUQUET = "Movistar+ IPLUSHD"

# Guía Koala de Movistar+ (7 días) y el mapa service reference -> canal que publica el mismo proyecto.
KOALA_EPG = "http://tropical.jungle-team.online/epg/koala7.xml.gz"
KOALA_MAP = "http://tropical.jungle-team.online/epg/koala7.channels.xml.gz"

DEFAULT_LLM_URL = "http://127.0.0.1:8080/v1"

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


@dataclass
class Config:
    """Todo lo que el servidor necesita antes de arrancar. Datos planos, sin globales."""

    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    verbose: bool = False
    allow_quit: bool = False

    # deco Enigma2
    e2_host: str = ""
    e2_port: int = DEFAULT_WEBIF_PORT
    e2_stream_port: int = DEFAULT_STREAM_PORT
    e2_user: str = ""
    e2_password: str = ""
    e2_bouquet: str = DEFAULT_BOUQUET

    # listas y guía
    update_minutes: int = 30
    epg_enabled: bool = True
    epg_hours: int = 6
    epg_source: str = KOALA_EPG
    epg_map_source: str = KOALA_MAP

    # asistente de IA (opcional, apagado por defecto)
    ai_enabled: bool = False
    llm_url: str = DEFAULT_LLM_URL
    llm_model: str = ""
    llm_api_key: str = ""
    llm_temperature: float = 0.2
    llm_max_tokens: int = 500
    llm_timeout: float = 120.0

    # video
    video_deinterlace: str = "auto"
    video_scaler: str = "lanczos"

    data_dir: Path = field(default_factory=lambda: default_data_dir(PROJECT_DIR))
    static_dir: Path = PACKAGE_DIR / "static"

    # fijados por línea de comandos o entorno: el valor guardado se ignora
    locked: frozenset[str] = frozenset()

    @property
    def loopback_only(self) -> bool:
        return self.host in LOOPBACK_HOSTS

    @property
    def update_seconds(self) -> float:
        return self.update_minutes * 60

    @property
    def webif_base(self) -> str:
        """``http://host:888`` del webif, sin barra final."""
        return f"http://{self.e2_host}:{self.e2_port}"

    @property
    def stream_base(self) -> str:
        """``http://host:8001`` del servidor de streaming del deco."""
        return f"http://{self.e2_host}:{self.e2_stream_port}"

    @property
    def configured(self) -> bool:
        return bool(self.e2_host)
