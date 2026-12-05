"""Dónde guarda el programa sus ficheros.

Desde el código deja ``data/`` junto al proyecto; instalado usa la carpeta de datos del usuario.
``KUA_DATA_DIR`` manda siempre (es lo que usa el contenedor para apuntar al volumen).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "KuaEnigma2"


def is_source_checkout(project_dir: Path) -> bool:
    """True cuando ``project_dir`` es la raíz del repositorio (tiene ``pyproject.toml``) y no estamos empaquetados."""
    return not getattr(sys, "frozen", False) and (project_dir / "pyproject.toml").is_file()


def user_data_dir(platform: str | None = None, env: dict[str, str] | None = None, home: Path | None = None) -> Path:
    """Carpeta de datos del usuario en cada sistema."""
    platform = platform or sys.platform
    env = os.environ if env is None else env
    home = home or Path.home()
    if platform.startswith("win"):
        return Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local") / APP_NAME
    if platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    return Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / "kuaenigma2"


def default_data_dir(project_dir: Path) -> Path:
    override = os.environ.get("KUA_DATA_DIR")
    if override:
        return Path(override).expanduser()
    return project_dir / "data" if is_source_checkout(project_dir) else user_data_dir()
