"""Cliente del deco Enigma2: webif (OpenWebif) y servidor de streaming.

Todo lo que sabemos del deco sale de aquí: los bouquets y sus canales
(``/web/getallservices``), el canal puesto (``/web/getcurrent``), los picons
(``/picon/<ref>.png``), las grabaciones (``/web/movielist``) y el propio vídeo
(``http://host:8001/<referencia>``).
"""

from __future__ import annotations

import base64
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from .config import Config

log = logging.getLogger(__name__)

TIMEOUT = 15
MAX_XML = 20_000_000
SEPARATOR = "1:64:"  # las entradas 1:64:x de un bouquet son cabeceras de sección, no canales


class Enigma2Error(Exception):
    """El deco no respondió o respondió algo que no entendemos (mensaje para el usuario)."""


def service_ref_ok(ref: str) -> bool:
    return bool(ref) and ":" in ref and not ref.startswith(SEPARATOR)


def picon_name(ref: str) -> str:
    """``1:0:19:749A:...`` -> ``1_0_19_749A_...`` (así nombra el deco los picons)."""
    return re.sub(r"[^0-9A-Za-z]+", "_", ref).strip("_")


def _text(node: ET.Element, tag: str) -> str:
    return (node.findtext(tag) or "").strip()


class Enigma2:
    """Acceso al webif del deco. Sin estado: cada método pregunta lo que necesita."""

    def __init__(self, config: Config) -> None:
        self.config = config

    # ---- transporte
    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "*/*", "User-Agent": "KuaEnigma2"}
        user = self.config.e2_user
        if user:
            token = base64.b64encode(f"{user}:{self.config.e2_password}".encode()).decode()
            headers["Authorization"] = "Basic " + token
        return headers

    def url(self, path: str) -> str:
        return self.config.webif_base + path

    def fetch(self, path: str, params: dict[str, str] | None = None, timeout: float = TIMEOUT) -> bytes:
        """GET al webif (nunca HEAD: el puerto 8001 contesta 400 a HEAD)."""
        url = self.url(path)
        if params:
            url += "?" + urllib.parse.urlencode(params)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(urllib.request.Request(url, headers=self._headers()), timeout=timeout) as response:
                body = response.read(MAX_XML + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise Enigma2Error(f"el deco respondió HTTP {exc.code} en {path}") from exc
        except urllib.error.URLError as exc:
            raise Enigma2Error(f"no se puede conectar con el deco en {self.config.webif_base}") from exc
        except OSError as exc:
            raise Enigma2Error(f"error de red con el deco: {exc}") from exc
        if len(body) > MAX_XML:
            raise Enigma2Error("la respuesta del deco es demasiado grande")
        return body

    def fetch_xml(self, path: str, params: dict[str, str] | None = None) -> ET.Element:
        body = self.fetch(path, params)
        try:
            return ET.fromstring(body)  # noqa: S314 - el deco es de confianza y el tamaño está acotado
        except ET.ParseError as exc:
            raise Enigma2Error(f"respuesta no válida del deco en {path}") from exc

    # ---- información
    def about(self) -> dict[str, Any]:
        root = self.fetch_xml("/web/about")
        node = root.find("e2about")
        if node is None:
            node = root
        return {
            "model": _text(node, "e2model"),
            "image": _text(node, "e2distroversion"),
            "image_version": _text(node, "e2imageversion"),
            "webif": _text(node, "e2webifversion"),
            "enigma": _text(node, "e2enigmaversion"),
            "mac": _text(node, "e2lanmac"),
        }

    def bouquets(self) -> list[dict[str, Any]]:
        """Los bouquets del deco, con su referencia y cuántos canales reales tienen."""
        root = self.fetch_xml("/web/getallservices")
        out: list[dict[str, Any]] = []
        for bouquet in root.findall("e2bouquet"):
            ref = _text(bouquet, "e2servicereference")
            name = _text(bouquet, "e2servicename")
            services = [s for s in bouquet.findall("./e2servicelist/e2service") if service_ref_ok(_text(s, "e2servicereference"))]
            if ref and name:
                out.append({"ref": ref, "name": name, "channels": len(services)})
        return out

    def channels(self, bouquet_name: str = "") -> list[dict[str, Any]]:
        """Canales del bouquet pedido (por nombre, sin distinguir mayúsculas) o de todos, sin repetir.

        Cada canal lleva su sección (las cabeceras ``----CINE----`` del bouquet) como categoría.
        """
        root = self.fetch_xml("/web/getallservices")
        wanted = bouquet_name.strip().lower()
        groups: list[tuple[str, ET.Element]] = []
        if wanted:
            all_bouquets = root.findall("e2bouquet")
            groups = [(_text(b, "e2servicename"), b) for b in all_bouquets if _text(b, "e2servicename").lower() == wanted]
            if not groups:  # no hay coincidencia exacta: vale la que lo contenga («Movistar» -> «Movistar+ IPLUSHD»)
                groups = [(_text(b, "e2servicename"), b) for b in all_bouquets if wanted in _text(b, "e2servicename").lower()]
            if not groups:
                raise Enigma2Error(f"el deco no tiene ningún bouquet llamado «{bouquet_name}»")
        else:
            groups = [(_text(b, "e2servicename"), b) for b in root.findall("e2bouquet")]

        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for bouquet_name_shown, bouquet in groups:
            section = ""
            for service in bouquet.findall("./e2servicelist/e2service"):
                ref = _text(service, "e2servicereference")
                name = _text(service, "e2servicename")
                if ref.startswith(SEPARATOR):
                    section = name.strip("- ").strip() or section
                    continue
                if not service_ref_ok(ref) or not name or ref in seen:
                    continue
                seen.add(ref)
                out.append(
                    {
                        "id": ref,
                        "name": name,
                        "ref": ref,
                        "category": section or bouquet_name_shown,
                        "bouquet": bouquet_name_shown,
                    }
                )
        return out

    def current(self) -> dict[str, str]:
        """El canal que tiene puesto el deco ahora mismo."""
        root = self.fetch_xml("/web/getcurrent")
        service = root.find("e2service")
        if service is None:
            return {"ref": "", "name": ""}
        return {"ref": _text(service, "e2servicereference"), "name": _text(service, "e2servicename")}

    # ---- vídeo y logos
    def stream_url(self, ref: str) -> str:
        return f"{self.config.stream_base}/{ref}"

    def recording_url(self, filename: str) -> str:
        return self.config.stream_base + urllib.parse.quote(filename, safe="/")

    def picon_url(self, ref: str) -> str:
        return f"{self.config.webif_base}/picon/{picon_name(ref)}.png"

    # ---- grabaciones programadas (temporizadores)
    def timers(self) -> list[dict[str, Any]]:
        """Los temporizadores del deco (grabaciones programadas), tal como los da ``/web/timerlist``."""
        root = self.fetch_xml("/web/timerlist")
        out = []
        for timer in root.findall(".//e2timer"):
            out.append(
                {
                    "ref": _text(timer, "e2servicereference"),
                    "name": _text(timer, "e2name"),
                    "begin": int(_text(timer, "e2timebegin") or 0),
                    "end": int(_text(timer, "e2timeend") or 0),
                    "state": _text(timer, "e2state"),
                    "disabled": _text(timer, "e2disabled") in ("1", "True", "true"),
                    "description": _text(timer, "e2description"),
                }
            )
        return out

    def add_timer(self, ref: str, begin: int, end: int, name: str, description: str = "") -> None:
        """Programa una grabación en el deco (sin cambiar de canal)."""
        root = self.fetch_xml(
            "/web/timeradd",
            {
                "sRef": ref,
                "begin": str(int(begin)),
                "end": str(int(end)),
                "name": name[:100],
                "description": description[:200],
                "eventId": "0",
                "justplay": "0",
                "disabled": "0",
                "repeated": "0",
            },
        )
        if _text(root, "e2state").lower() != "true":
            raise Enigma2Error(_text(root, "e2statetext") or "el deco no aceptó el temporizador")

    def delete_timer(self, ref: str, begin: int, end: int) -> None:
        root = self.fetch_xml(
            "/web/timerdelete",
            {"sRef": ref, "begin": str(int(begin)), "end": str(int(end))},
        )
        if _text(root, "e2state").lower() != "true":
            raise Enigma2Error(_text(root, "e2statetext") or "el deco no borró el temporizador")

    # ---- grabaciones
    def movies(self, directory: str = "") -> dict[str, Any]:
        """Contenido de una carpeta de grabaciones: subcarpetas y películas."""
        root = self.fetch_xml("/web/movielist", {"dirname": directory} if directory else None)
        dirs = [(loc.text or "").strip() for loc in root.findall("./e2locations/e2location")]
        dirs = [d for d in dirs if d and "trash" not in d.lower() and "lost+found" not in d.lower()]
        items = []
        for movie in root.findall("e2movie"):
            items.append(
                {
                    "title": _text(movie, "e2title"),
                    "description": _text(movie, "e2descriptionextended") or _text(movie, "e2description"),
                    "service": _text(movie, "e2servicename"),
                    "time": _text(movie, "e2time"),
                    "length": _text(movie, "e2length"),
                    "size": _text(movie, "e2filesize"),
                    "file": _text(movie, "e2filename"),
                    "ref": _text(movie, "e2servicereference"),
                }
            )
        return {"dir": directory, "dirs": [d for d in dirs if d and d != "trashcan"], "movies": items}
