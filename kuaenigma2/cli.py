"""Arranque desde la línea de comandos."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__
from .app import App
from .config import DEFAULT_PORT, DEFAULT_STREAM_PORT, Config
from .server import create_server


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kuaenigma2", description=f"{APP_NAME}: visor web de los canales de un deco Enigma2")
    parser.add_argument("--host", default="127.0.0.1", help="dirección donde escuchar (127.0.0.1)")
    parser.add_argument("--lan", action="store_true", help="escuchar en toda la red local (0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"puerto (${DEFAULT_PORT})")
    parser.add_argument("--deco", default=_env("E2_HOST"), help="IP o nombre del deco (env E2_HOST)")
    parser.add_argument("--webif-port", type=int, default=int(_env("E2_PORT", "888")), help="puerto del webif (888)")
    parser.add_argument("--stream-port", type=int, default=int(_env("E2_STREAM_PORT", str(DEFAULT_STREAM_PORT))), help="puerto de streaming (8001)")
    parser.add_argument("--user", default=_env("E2_USER"), help="usuario del webif (env E2_USER)")
    parser.add_argument("--password", default=_env("E2_PASSWORD"), help="contraseña del webif (env E2_PASSWORD)")
    parser.add_argument("--bouquet", default=_env("E2_BOUQUET", ""), help="bouquet de canales (vacío: todos)")
    parser.add_argument("--data-dir", default="", help="dónde guardar canales, guía y ajustes")
    parser.add_argument("--no-epg", action="store_true", help="no descargar la guía de Koala")
    parser.add_argument("--verbose", "-v", action="store_true", help="más detalle en el registro")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--no-browser", action="store_true", help="no abrir el navegador al arrancar")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = Config(
        host="0.0.0.0" if args.lan else args.host,  # noqa: S104 - elección explícita con --lan
        port=args.port,
        verbose=args.verbose,
        e2_host=args.deco,
        e2_port=args.webif_port,
        e2_stream_port=args.stream_port,
        e2_user=args.user,
        e2_password=args.password,
        epg_enabled=not args.no_epg,
    )
    locked = set()
    if args.deco:
        config.e2_bouquet = args.bouquet or config.e2_bouquet
    if args.data_dir:
        config.data_dir = Path(args.data_dir).expanduser()
    for name, given in (
        ("e2_host", args.deco),
        ("e2_port", args.webif_port != 888),
        ("e2_stream_port", args.stream_port != 8001),
        ("e2_user", bool(args.user)),
        ("e2_password", bool(args.password)),
        ("e2_bouquet", bool(args.bouquet)),
    ):
        if given:
            locked.add(name)
    config.locked = frozenset(locked)

    app = App(config)
    try:
        server = create_server(app)
    except OSError as exc:
        print(f"No se puede abrir {config.host}:{config.port} ({exc}). Prueba con --port.", file=sys.stderr)
        return 1
    app.start_background()
    shown = "127.0.0.1" if config.host in ("0.0.0.0", "::") else config.host  # noqa: S104
    url = f"http://{shown}:{config.port}/"
    logging.getLogger(__name__).info("%s %s en %s", APP_NAME, __version__, url)
    if config.e2_host:
        logging.getLogger(__name__).info("deco: %s (webif %s, vídeo %s)", config.e2_host, config.webif_base, config.stream_base)
    else:
        logging.getLogger(__name__).info("sin deco configurado: abre Ajustes y escribe su dirección")
    if not args.no_browser and config.loopback_only:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    def _stop(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _stop)
        except (ValueError, OSError):
            pass
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
