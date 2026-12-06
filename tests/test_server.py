"""El guardián de origen: abrir la página desde un enlace de fuera sí, pedir datos desde fuera no."""

from __future__ import annotations

import http.client
import threading
from pathlib import Path

import pytest

from kuaenigma2.app import App
from kuaenigma2.config import Config
from kuaenigma2.server import create_server

NAVEGACION = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
FETCH = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}


@pytest.fixture()
def servidor(tmp_path: Path):
    # como el contenedor: --lan, así que el guardián de Host (loopback_only) no entra en juego
    app = App(Config(host="0.0.0.0", port=0, data_dir=tmp_path))  # noqa: S104
    server = create_server(app)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        yield "127.0.0.1", server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        app.close()


def _pide(servidor, path: str, headers: dict[str, str] | None = None, method: str = "GET") -> tuple[int, bytes]:
    host, port = servidor
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        conn.request(method, path, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def test_un_enlace_de_otro_sitio_abre_la_pagina(servidor):
    codigo, cuerpo = _pide(servidor, "/", {**NAVEGACION, "Referer": "http://192.168.2.22:3000/"})
    assert codigo == 200
    assert b"KuaEnigma2" in cuerpo


def test_un_enlace_de_otro_sitio_no_pide_la_api(servidor):
    codigo, cuerpo = _pide(servidor, "/api/version", NAVEGACION)
    assert codigo == 403
    assert b"otro origen" in cuerpo


def test_un_fetch_de_otro_sitio_no_pasa(servidor):
    codigo, cuerpo = _pide(servidor, "/api/version", FETCH)
    assert codigo == 403
    assert b"otro origen" in cuerpo


def test_el_mismo_origen_sigue_pasando(servidor):
    propio = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}
    codigo, cuerpo = _pide(servidor, "/api/version", propio)
    assert codigo == 200
    assert b"kuaenigma2" in cuerpo


def test_un_post_de_otro_sitio_no_pasa(servidor):
    codigo, cuerpo = _pide(
        servidor,
        "/api/refresh",
        {**NAVEGACION, "Origin": "http://malo.example"},
        method="POST",
    )
    assert codigo == 403
    assert b"origen" in cuerpo


def test_un_origin_de_otro_host_no_pasa(servidor):
    codigo, cuerpo = _pide(servidor, "/api/version", {"Sec-Fetch-Site": "same-origin", "Origin": "http://malo.example"})
    assert codigo == 403
    assert b"origen no permitido" in cuerpo


def test_el_origin_https_detras_del_proxy_no_se_rechaza(servidor):
    cabeceras = {
        "Host": "kuaenigma2-minipc.local.sendouken.com",
        "Origin": "https://kuaenigma2-minipc.local.sendouken.com",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
    }
    codigo, cuerpo = _pide(servidor, "/api/version", cabeceras)
    assert codigo == 200, cuerpo
