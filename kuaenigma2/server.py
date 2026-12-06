"""Capa HTTP: ficheros estáticos, la API JSON y el proxy de vídeo (MPEG-TS)."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .ai import ModelError
from .app import App
from .enigma2 import Enigma2, Enigma2Error
from .net import Blocked, host_of
from .settings import BY_NAME
from .stream import sanitize_ref

log = logging.getLogger(__name__)
access_log = logging.getLogger("kuaenigma2.access")

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".json": "application/json",
    ".woff2": "font/woff2",
}
CSP = (
    "default-src 'self'; img-src 'self' data:; font-src 'self' data:; media-src 'self' blob: data:; "
    "connect-src 'self'; worker-src 'self' blob:; script-src 'self'; style-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)
MAX_BODY = 16384
MAX_PROXY_URL = 4096
CHUNK = 65536
BAD_DIRS = ("..",)


class KuaServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128
    allow_reuse_address = os.name != "nt"

    def __init__(self, address: tuple[str, int], app: App) -> None:
        self.app = app
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = f"KuaEnigma2/{__version__}"
    sys_version = ""
    server: KuaServer  # type: ignore[assignment]
    _body_read = False

    @property
    def app(self) -> App:
        return self.server.app

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        access_log.debug("%s " + format, self.address_string(), *args)

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        super().end_headers()

    # ---- ayudas
    def _send(self, code: int, body: bytes = b"", ctype: str = "application/json; charset=utf-8", extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj: Any) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), extra={"Cache-Control": "no-store"})

    def _body(self, limit: int = MAX_BODY) -> dict[str, Any]:
        self._body_read = True
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if 0 < length <= limit:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            pass
        return {}

    def _guard(self) -> bool:
        """Rechaza peticiones que no vienen de nuestra propia página (CSRF y DNS rebinding)."""
        host = self.headers.get("Host", "")
        if self.app.config.loopback_only:
            try:
                name = (urllib.parse.urlsplit("//" + host).hostname or "").lower()
            except ValueError:
                name = ""
            if name not in ("localhost", "127.0.0.1", "::1"):
                self._json(403, {"error": "host no permitido"})
                return False
        # Abrir la página desde un enlace de otro sitio (el homepage, un marcador, un chat) es una
        # navegación de primer nivel: ese sitio no puede leer la respuesta, así que se permite. Todo
        # lo demás (fetch, iframe, img, POST) sigue exigiendo el mismo origen.
        sitio = self.headers.get("Sec-Fetch-Site", "same-origin")
        if not self._incoming_link() and sitio not in ("same-origin", "none"):
            self._json(403, {"error": "petición de otro origen"})
            return False
        # El esquema no se compara: detrás de un proxy HTTPS (NPM) el Origin es https y el Host no lo dice.
        origin = self.headers.get("Origin")
        if origin and host_of(origin) != host_of("//" + host):
            self._json(403, {"error": "origen no permitido"})
            return False
        return True

    def _incoming_link(self) -> bool:
        """Un navegador abriendo una página nuestra desde un enlace de fuera (GET de primer nivel)."""
        if self.command not in ("GET", "HEAD"):
            return False
        if self.headers.get("Sec-Fetch-Mode", "") != "navigate":
            return False
        if self.headers.get("Sec-Fetch-Dest", "") != "document":
            return False
        path = urllib.parse.urlsplit(self.path).path
        return not path.startswith(("/api/", "/proxy", "/stream", "/rec", "/picon"))

    # ---- GET
    def do_GET(self) -> None:
        parts = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parts.query)
        if not self._guard():
            return

        def arg(name: str, limit: int = 4096) -> str:
            return query.get(name, [""])[0][:limit]

        app, path = self.app, parts.path
        if path == "/api/channels":
            self._json(200, app.channels_payload())
        elif path == "/api/version":
            self._json(200, {"version": __version__, "name": "kuaenigma2"})
        elif path == "/api/status":
            self._json(200, app.status_payload())
        elif path == "/api/epg/multi":
            hours = arg("h", 3) or "4"
            try:
                self._json(200, app.epg.payload_multi(int(hours)))
            except ValueError:
                self._json(400, {"error": "horas no válidas"})
        elif path == "/api/epg":
            self._json(200, app.epg.payload(arg("id", 200)))
        elif path == "/api/recordings":
            self._recordings(arg("dir", 300))
        elif path == "/api/tracks":
            self._tracks(arg("ref", 200))
        elif path == "/api/timers":
            self._timers(arg("ref", 200))
        elif path == "/api/bouquets":
            self._bouquets()
        elif path == "/api/settings":
            self._json(200, app.settings.snapshot())
        elif path == "/proxy":
            self._proxy(arg("u", MAX_PROXY_URL + 1))
        elif path == "/stream":
            self._stream(arg("ref", 200), arg("q", 10) == "low", arg("a", 6))
        elif path == "/rec":
            self._recording(arg("file", 600))
        elif path == "/picon":
            self._picon(arg("ref", 200))
        else:
            self._static(path)

    do_HEAD = do_GET

    # ---- POST
    def do_POST(self) -> None:
        try:
            self._post()
        finally:
            if not self._body_read:
                self._discard_body()

    def _discard_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if 0 < length <= MAX_BODY:
                self.connection.settimeout(5)
                self.rfile.read(length)
        except (ValueError, OSError):
            pass

    def _post(self) -> None:
        if not self._guard():
            return
        app = self.app
        path = urllib.parse.urlsplit(self.path).path
        body = self._body()
        if path == "/api/refresh":
            result: dict[str, Any] = {"ok": False}
            try:
                result.update(app.feeds.sync(force=True), channels_ok=True)
            except Enigma2Error as exc:
                result.update(error=str(exc), channels_ok=False)
            if app.config.epg_enabled:
                epg = app.epg.sync(force=True)
                result["epg"] = {"channels": epg.get("channels", 0), "error": epg.get("error")}
            self._json(200 if result.get("channels_ok") else 502, result)
        elif path == "/api/settings":
            changed, errors = app.settings.update(body.get("changes"))
            if errors:
                self._json(400, {"ok": False, "errors": errors})
                return
            app.apply_settings(changed)
            self._json(200, {"ok": True, "changed": changed, "settings": app.settings.snapshot()})
        elif path == "/api/stop":
            ref = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("ref", [""])[0][:200]
            if not sanitize_ref(ref):
                self._json(400, {"error": "canal no válido"})
                return
            stopped = app.stop_stream(ref)
            self._json(200, {"ok": True, "stopped": stopped})
        elif path == "/api/timers":
            self._add_timer(body)
        elif path == "/api/timers/delete":
            self._delete_timer(body)
        elif path == "/api/settings/test/deco":
            self._test_deco(body)
        elif path == "/api/settings/test/ai":
            self._test_ai(body)
        elif path == "/api/ai":
            self._ask_ai(body)
        elif path == "/api/recordings/refresh":
            self._json(200, {"ok": True})
        elif path == "/api/quit":
            if not app.config.allow_quit:
                self._json(404, {"error": "no existe"})
                return
            self._json(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True, name="quit").start()
        else:
            self._json(404, {"error": "no existe"})

    # ---- deco
    def _bouquets(self) -> None:
        try:
            self._json(200, {"bouquets": self.app.deco.bouquets()})
        except Enigma2Error as exc:
            self._json(502, {"error": str(exc), "bouquets": []})

    def _test_deco(self, body: dict[str, Any]) -> None:
        base = self.app.config
        overrides: dict[str, Any] = {}
        for name in ("e2_host", "e2_port", "e2_stream_port", "e2_user", "e2_password"):
            if name in body:
                try:
                    overrides[name] = BY_NAME[name].clean(body.get(name))
                except ValueError as exc:
                    self._json(400, {"ok": False, "error": f"{name}: {exc}"})
                    return
        probe = Enigma2(
            type(base)(
                e2_host=overrides.get("e2_host", base.e2_host),
                e2_port=overrides.get("e2_port", base.e2_port),
                e2_stream_port=overrides.get("e2_stream_port", base.e2_stream_port),
                e2_user=overrides.get("e2_user", base.e2_user),
                e2_password=overrides.get("e2_password", base.e2_password),
            )
        )
        try:
            about = probe.about()
            bouquets = probe.bouquets()
        except Enigma2Error as exc:
            self._json(200, {"ok": False, "error": str(exc)})
            return
        self._json(200, {"ok": True, "about": about, "bouquets": bouquets})

    def _recordings(self, directory: str) -> None:
        if any(bad in directory for bad in BAD_DIRS) or (directory and not directory.startswith("/")):
            self._json(400, {"error": "carpeta no válida"})
            return
        try:
            data = self.app.deco.movies(directory)
        except Enigma2Error as exc:
            self._json(502, {"error": str(exc)})
            return
        for movie in data["movies"]:
            movie["url"] = "/rec?file=" + urllib.parse.quote(movie["file"], safe="")
        self._json(200, data)

    def _ask_ai(self, body: dict[str, Any]) -> None:
        app = self.app
        if not app.config.ai_enabled:
            self._json(404, {"error": "la IA está desactivada (Ajustes ▸ Asistente de IA)"})
            return
        try:
            self._json(200, app.assistant.ask(body.get("q")))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except ModelError as exc:
            self._json(502, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - una respuesta rara del modelo no debe tumbar el hilo
            self._json(502, {"error": f"respuesta del modelo no válida ({type(exc).__name__})"})

    def _test_ai(self, body: dict[str, Any]) -> None:
        app = self.app
        try:
            url = BY_NAME["llm_url"].clean(body.get("url")) if body.get("url") else None
            key = body.get("api_key") if isinstance(body.get("api_key"), str) else None
            self._json(200, {"ok": True, "models": app.assistant.list_models(url, key)})
        except (ValueError, ModelError) as exc:
            self._json(200, {"ok": False, "error": str(exc)})

    # ---- estáticos, logos y vídeo
    def _static(self, path: str) -> None:
        root = self.app.config.static_dir.resolve()
        try:
            target = (root / (urllib.parse.unquote(path).lstrip("/") or "index.html")).resolve()
            target.relative_to(root)
            if not target.is_file():
                raise FileNotFoundError
            stat = target.stat()
        except (ValueError, OSError):
            self._send(404, b'{"error":"no existe"}')
            return
        etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        self._send(
            200,
            target.read_bytes(),
            CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream"),
            {"ETag": etag, "Cache-Control": "no-cache"},
        )

    def _picon(self, ref: str) -> None:
        logo = self.app.logos.get(ref)
        if logo is None:
            self._send(404, b"")
            return
        self._send(200, logo[1], logo[0], {"Cache-Control": "public, max-age=86400"})

    # ---- vídeo
    def _tracks(self, ref: str) -> None:
        """Pistas de audio conocidas de un canal (se aprenden al abrirlo; nunca se sondea desde aquí)."""
        cached = self.app.track_cache.get(ref) if sanitize_ref(ref) else None
        if cached:
            self._json(200, {"tracks": cached["tracks"], "default": cached["default"]})
        else:
            self._json(200, {"tracks": [], "default": 0})

    def _stream(self, ref: str, low: bool = False, audio: str = "") -> None:
        app = self.app
        if not app.config.configured or not sanitize_ref(ref) or not app.store.find_channel(ref):
            self._json(404, {"error": "canal desconocido"})
            return
        track = int(audio) if audio.isdigit() else None
        self._video(self._urls(ref), ref, low, track)

    def _urls(self, ref: str) -> list[str]:
        """El puerto configurado primero (8001 por defecto) y el otro como plan B (8002 descifra)."""
        cfg = self.app.config
        first = cfg.e2_stream_port if cfg.e2_stream_port in (8001, 8002) else 8001
        other = 8001 if first != 8001 else 8002
        return [f"http://{cfg.e2_host}:{first}/{ref}", f"http://{cfg.e2_host}:{other}/{ref}"]

    def _recording(self, path: str) -> None:
        if not path.startswith("/") or ".." in path or len(path) > 600:
            self._json(400, {"error": "grabación no válida"})
            return
        cfg = self.app.config
        ref = "1:0:0:0:0:0:0:0:0:0:" + path  # así referencia el deco sus grabaciones
        url = f"http://{cfg.e2_host}:8001/{urllib.parse.quote(ref, safe=':')}"
        if not self.app.streamer.ffmpeg():
            self._json(502, {"error": "para ver grabaciones hace falta ffmpeg en la imagen"})
            return
        try:
            process = self.app.streamer.start_file(url)
        except OSError as exc:
            self._json(502, {"error": f"no se pudo arrancar ffmpeg: {exc}"})
            return
        self.app.add_stream(ref, process.kill)
        try:
            self._relay_process(process)
        finally:
            self.app.drop_stream(ref, process.kill)

    # ---- grabaciones programadas
    def _timers(self, ref: str = "") -> None:
        try:
            timers = self.app.deco.timers()
        except Enigma2Error as exc:
            self._json(502, {"error": str(exc)})
            return
        if ref:
            timers = [t for t in timers if t["ref"] == ref]
        self._json(200, {"timers": timers})

    def _timer_args(self, body: dict[str, Any]) -> tuple[str, int, int, str, str]:
        ref = body.get("ref")
        if not isinstance(ref, str) or not sanitize_ref(ref) or not self.app.store.find_channel(ref):
            raise ValueError("canal no válido")
        try:
            begin, end = int(body.get("begin")), int(body.get("end"))
        except (TypeError, ValueError) as exc:
            raise ValueError("horas no válidas") from exc
        now = time.time()
        if begin < now - 600 or end <= begin or end - begin > 24 * 3600 or begin > now + 40 * 86400:
            raise ValueError("el horario del programa no es válido")
        name = str(body.get("name") or "").strip()[:120]
        if not name:
            raise ValueError("falta el nombre del programa")
        return ref, begin, end, name, str(body.get("description") or "").strip()[:300]

    def _add_timer(self, body: dict[str, Any]) -> None:
        try:
            ref, begin, end, name, description = self._timer_args(body)
            for timer in self.app.deco.timers():
                if timer["ref"] == ref and abs(timer["begin"] - begin) <= 90:
                    self._json(409, {"ok": False, "error": "ese programa ya está programado"})
                    return
            self.app.deco.add_timer(ref, begin, end, name, description)
        except ValueError as exc:
            self._json(400, {"ok": False, "error": str(exc)})
            return
        except Enigma2Error as exc:
            self._json(502, {"ok": False, "error": str(exc)})
            return
        self._json(200, {"ok": True, "timer": {"ref": ref, "begin": begin, "end": end, "name": name}})

    def _delete_timer(self, body: dict[str, Any]) -> None:
        ref = body.get("ref")
        if not isinstance(ref, str) or not sanitize_ref(ref):
            self._json(400, {"ok": False, "error": "canal no válido"})
            return
        try:
            begin, end = int(body.get("begin")), int(body.get("end"))
        except (TypeError, ValueError):
            self._json(400, {"ok": False, "error": "horas no válidas"})
            return
        try:
            self.app.deco.delete_timer(ref, begin, end)
        except Enigma2Error as exc:
            self._json(502, {"ok": False, "error": str(exc)})
            return
        self._json(200, {"ok": True})

    def _video(self, urls: str | list[str], key: str, low: bool = False, audio: int | None = None) -> None:
        """Directo si el canal ya es H.264/AAC y tiene una sola pista; si no, ffmpeg lo convierte sobre la marcha."""
        app = self.app
        candidates = [urls] if isinstance(urls, str) else urls
        response = probe = initial = None
        last: RuntimeError | None = None
        for attempt in range(4):  # tres reintentos antes de dar el canal por perdido
            # los dos primeros intentos solo por el puerto principal: el de reserva suele transcodificar el
            # deco a menor resolución y solo debe usarse cuando el principal no responde de ninguna forma
            urls = candidates[:1] if attempt < 2 else candidates
            try:
                response, probe, initial = app.streamer.open_stream(urls, key)
                break
            except RuntimeError as exc:
                last = exc
                if attempt < 3:
                    time.sleep(0.6 * (attempt + 1))
        if response is None or probe is None or initial is None:
            self._json(502, {"error": str(last) if last else "no se pudo abrir el canal"})
            return
        app.remember_tracks(key, probe)
        single = len(probe.audio_tracks) <= 1
        if probe.direct and single and audio in (None, probe.audio_default):
            app.add_stream(key, response.close)
            try:
                self._relay_response(response, initial, "direct")
            finally:
                app.drop_stream(key, response.close)
            return
        if not app.streamer.ffmpeg():
            response.close()
            self._json(502, {
                "error": f"el canal va en {probe.vcodec}/{','.join(probe.acodecs)} y hace falta ffmpeg para convertirlo",
            })
            return
        # el vídeo H.264 se copia tal cual (calidad intacta); solo el audio se pasa a AAC
        copy_video = probe.copyable
        try:
            process = app.streamer.start_pipe(probe, response, initial, low, audio, copy_video)
        except OSError as exc:
            response.close()
            self._json(502, {"error": f"no se pudo arrancar ffmpeg: {exc}"})
            return
        app.add_stream(key, process.kill)
        try:
            self._relay_process(process, "remux" if copy_video else "transcode")
        finally:
            app.drop_stream(key, process.kill)

    def _relay_process(self, process: Any, mode: str = "") -> None:
        try:
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Cache-Control", "no-store")
            if mode:
                self.send_header("X-Kua-Mode", mode)
            self.end_headers()
            assert process.stdout is not None
            while True:
                chunk = process.stdout.read(CHUNK)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (OSError, ValueError):
            pass
        finally:
            if process.poll() is None:
                process.kill()

    def _relay_response(self, response: Any, initial: bytes = b"", mode: str = "") -> None:
        try:
            self.send_response(response.status)
            self.send_header("Content-Type", "video/mp2t")
            for key in ("Content-Length", "Content-Range", "Accept-Ranges"):
                if response.headers.get(key):
                    self.send_header(key, response.headers[key])
            self.send_header("Cache-Control", "no-store")
            if mode:
                self.send_header("X-Kua-Mode", mode)
            self.end_headers()
            if initial:
                self.wfile.write(initial)
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (OSError, ValueError):
            pass
        finally:
            try:
                response.close()
            except OSError:
                pass

    def _relay_deco(self, url: str) -> None:
        app = self.app
        headers = {}
        if self.headers.get("Range"):
            headers["Range"] = self.headers["Range"]
        if app.config.e2_user:
            import base64

            token = base64.b64encode(f"{app.config.e2_user}:{app.config.e2_password}".encode()).decode()
            headers["Authorization"] = "Basic " + token
        try:
            response = app.net.open(url, headers, True, 30)
        except (Blocked, urllib.error.HTTPError, OSError) as exc:
            self._json(502, {"error": f"deco: {type(exc).__name__}"})
            return
        try:
            with response:
                self.send_response(response.status)
                self.send_header("Content-Type", "video/mp2t")
                for key in ("Content-Length", "Content-Range", "Accept-Ranges"):
                    if response.headers.get(key):
                        self.send_header(key, response.headers[key])
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (OSError, ValueError):
            pass

    def _proxy(self, url: str) -> None:
        """Pasa el MPEG-TS del deco al navegador (con su usuario y clave, si los hay)."""
        if not url or len(url) > MAX_PROXY_URL:
            self._json(400, {"error": "falta u"})
            return
        app = self.app
        if not app.config.configured or host_of(url) != app.config.e2_host.lower():
            self._json(403, {"error": "solo se sirve el deco configurado"})
            return
        headers = {}
        if self.headers.get("Range"):
            headers["Range"] = self.headers["Range"]
        if app.config.e2_user:
            import base64

            token = base64.b64encode(f"{app.config.e2_user}:{app.config.e2_password}".encode()).decode()
            headers["Authorization"] = "Basic " + token
        try:
            response = app.net.open(url, headers, True, 30)
        except Blocked as exc:
            self._json(403, {"error": str(exc)})
            return
        except urllib.error.HTTPError as exc:
            exc.close()
            self._json(exc.code if 400 <= exc.code < 600 else 502, {"error": f"deco: HTTP {exc.code}"})
            return
        except Exception as exc:  # noqa: BLE001
            self._json(502, {"error": f"deco: {type(exc).__name__}"})
            return
        try:
            with response:
                self.send_response(response.status)
                self.send_header("Content-Type", response.headers.get("Content-Type") or "video/mp2t")
                for key in ("Content-Length", "Content-Range", "Accept-Ranges"):
                    if response.headers.get(key):
                        self.send_header(key, response.headers[key])
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (OSError, ValueError):
            pass  # el navegador cambió de canal o el deco cerró la conexión


def create_server(app: App) -> KuaServer:
    return KuaServer((app.config.host, app.config.port), app)
