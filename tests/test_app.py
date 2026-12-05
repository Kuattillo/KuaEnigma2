"""El registro de conexiones de vídeo: el botón «Parar deco» cierra todas las del canal."""

from __future__ import annotations

from pathlib import Path

from kuaenigma2.app import App
from kuaenigma2.config import Config


def _app(tmp_path: Path) -> App:
    return App(Config(e2_host="192.168.1.50", data_dir=tmp_path))


def test_stop_stream_closes_everything_once(tmp_path):
    app = _app(tmp_path)
    closed = []
    app.add_stream("ref", lambda: closed.append("a"))
    app.add_stream("ref", lambda: closed.append("b"))
    assert app.stop_stream("ref") == 2
    assert closed == ["a", "b"]
    assert app.stop_stream("ref") == 0  # la segunda vez ya no hay nada


def test_drop_stream_keeps_the_others(tmp_path):
    app = _app(tmp_path)
    closed = []
    first = lambda: closed.append("first")  # noqa: E731
    second = lambda: closed.append("second")  # noqa: E731
    app.add_stream("ref", first)
    app.add_stream("ref", second)
    app.drop_stream("ref", first)
    assert app.stop_stream("ref") == 1
    assert closed == ["second"]


def test_stop_stream_of_another_channel_does_nothing(tmp_path):
    app = _app(tmp_path)
    closed = []
    app.add_stream("otro", lambda: closed.append("x"))
    assert app.stop_stream("ref") == 0
    assert closed == []
