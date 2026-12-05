"""Analizador de transporte: PAT/PMT, programa correcto y filtro de un solo programa."""

from __future__ import annotations

from kuaenigma2.config import Config
from kuaenigma2.stream import (
    AudioTrack,
    Probe,
    Streamer,
    TransportFilter,
    _parse_pat,
    _pmt_pids,
    _scrambled,
    _sections,
    crc32_mpeg,
    parse_probe,
    service_id,
)


def _packet(pid: int, payload: bytes, pusi: bool = False, cc: int = 0) -> bytes:
    header = bytes([0x47, (0x40 if pusi else 0x00) | ((pid >> 8) & 0x1F), pid & 0xFF, 0x10 | (cc & 0x0F)])
    body = payload.ljust(184, b"\xFF")[:184]
    return header + body


def _pat(programs: list[tuple[int, int]], tsid: int = 1) -> bytes:
    body = bytearray([(tsid >> 8) & 0xFF, tsid & 0xFF, 0xC1, 0x00, 0x00])
    for program, pid in programs:
        body += bytes([(program >> 8) & 0xFF, program & 0xFF, 0xE0 | ((pid >> 8) & 0x1F), pid & 0xFF])
    section = bytearray(b"\x00")
    length = len(body) + 4
    section += bytes([0xB0 | ((length >> 8) & 0x0F), length & 0xFF]) + body
    section += crc32_mpeg(bytes(section)).to_bytes(4, "big")
    return b"\x00" + bytes(section)


def _pmt(program: int, pcr_pid: int, streams: list[tuple[int, int]]) -> bytes:
    body = bytearray([(program >> 8) & 0xFF, program & 0xFF, 0xC1, 0x00, 0x00])
    body += bytes([0xE0 | ((pcr_pid >> 8) & 0x1F), pcr_pid & 0xFF, 0xF0, 0x00])
    for stream_type, pid in streams:
        body += bytes([stream_type, 0xE0 | ((pid >> 8) & 0x1F), pid & 0xFF, 0xF0, 0x00])
    section = bytearray(b"\x02")
    length = len(body) + 4
    section += bytes([0xB0 | ((length >> 8) & 0x0F), length & 0xFF]) + body
    section += crc32_mpeg(bytes(section)).to_bytes(4, "big")
    return b"\x00" + bytes(section)


def _mux(programs: list[tuple[int, int, int, list[tuple[int, int]]]], want: int) -> bytes:
    """PAT con varios programas y los PMT de cada uno."""
    pat = _pat([(program, pid) for program, pid, _pcr, _es in programs])
    data = _packet(0, pat, pusi=True)
    for program, pmt_pid, pcr, streams in programs:
        data += _packet(pmt_pid, _pmt(program, pcr, streams), pusi=True)
    return data


def test_sections_parse_pat_and_pmt():
    data = _mux(
        [
            (30601, 0x0401, 0x0065, [(0x02, 0x00AB), (0x03, 0x007C)]),
            (30610, 0x0402, 0x1433, [(0x02, 0x00AB), (0x04, 0x007D)]),
        ],
        want=30610,
    )
    pat = {}
    for _pid, section in _sections(data, 0):
        pat.update(_parse_pat(section))
    assert pat == {30601: 0x0401, 30610: 0x0402}
    pmt = [s for _p, s in _sections(data, 0x0402)][0]
    pcr, video, vtypes, atypes = _pmt_pids(pmt)
    assert (pcr, video, vtypes, atypes) == (0x1433, 0x00AB, (0x02,), (0x04,))


def test_probe_picks_the_program_of_the_reference():
    data = _mux(
        [
            (30601, 0x0401, 0x0065, [(0x02, 0x0065)]),
            (30610, 0x0402, 0x1433, [(0x1B, 0x00AB), (0x0F, 0x007D)]),
        ],
        want=30610,
    )
    probe = parse_probe(data, "1:0:1:7792:424:1:C00000:0:0:0:", "http://deco:8001/ref")
    assert probe.sid == 30610
    assert probe.vcodec == "h264"
    assert probe.acodecs == ("aac",)
    assert probe.direct is True
    assert probe.program_index == 2  # segundo programa de la PAT
    assert 0x00AB in probe.es_pids


def test_mpeg2_is_not_direct():
    data = _mux([(30610, 0x0402, 0x1433, [(0x02, 0x00AB), (0x03, 0x007D)])], want=30610)
    probe = parse_probe(data, "1:0:1:7792:424:1:C00000:0:0:0:", "http://deco:8001/ref")
    assert probe.direct is False
    assert probe.vcodec == "mpeg2"


def test_scrambled_detection():
    data = bytearray(_mux([(30610, 0x0402, 0x1433, [(0x02, 0x00AB)])], want=30610))
    clear = bytes(data)
    assert _scrambled(clear) is False
    data[188 + 3] |= 0x80  # scrambling_control = 2 en el segundo paquete
    assert _scrambled(bytes(data)) is True


def test_filter_rewrites_pat_to_a_single_program():
    data = _mux(
        [
            (30601, 0x0401, 0x0065, [(0x02, 0x0065)]),
            (30610, 0x0402, 0x1433, [(0x02, 0x00AB), (0x03, 0x007D)]),
        ],
        want=30610,
    )
    probe = parse_probe(data, "1:0:1:7792:424:1:C00000:0:0:0:", "http://deco:8001/ref")
    data += _packet(0x00AB, b"\x00" * 20)  # vídeo del programa pedido
    data += _packet(0x007D, b"\x00" * 20)  # audio del programa pedido
    data += _packet(0x0065, b"\x00" * 20)  # vídeo del otro programa
    out = TransportFilter(probe).feed(data)
    pids = {((out[i + 1] & 0x1F) << 8) | out[i + 2] for i in range(0, len(out), 188)}
    assert pids == {0, 0x0402, 0x00AB, 0x007D}
    assert 0x0065 not in pids  # el vídeo del otro programa no pasa
    pat = [out[i : i + 188] for i in range(0, len(out), 188) if out[i + 1] & 0x40 and ((out[i + 1] & 0x1F) << 8) | out[i + 2] == 0]
    assert pat, "el filtro debe emitir una PAT"
    section = pat[0][5:]
    assert _parse_pat(section) == {30610: 0x0402}


def test_service_id():
    assert service_id("1:0:1:7792:424:1:C00000:0:0:0:") == 0x7792
    assert service_id("basura") == 0


def test_probe_dataclass_defaults():
    probe = Probe(vcodec="h264", acodecs=("aac",), direct=True)
    assert probe.program_index == 1 and probe.es_pids == ()


def _pmt_with_audio(program: int, streams: list[tuple[int, int, bytes]]) -> bytes:
    """PMT con descriptores por flujo (para probar idiomas)."""
    body = bytearray([(program >> 8) & 0xFF, program & 0xFF, 0xC1, 0x00, 0x00, 0xE0 | 0x01, 0x01, 0xF0, 0x00])
    for stream_type, pid, descriptor in streams:
        body += bytes([stream_type, 0xE0 | ((pid >> 8) & 0x1F), pid & 0xFF, 0xF0 | ((len(descriptor) >> 8) & 0x0F), len(descriptor) & 0xFF])
        body += descriptor
    section = bytearray(b"\x02")
    length = len(body) + 4
    section += bytes([0xB0 | ((length >> 8) & 0x0F), length & 0xFF]) + body
    section += crc32_mpeg(bytes(section)).to_bytes(4, "big")
    return b"\x00" + bytes(section)


def _lang(code: str) -> bytes:
    return bytes([0x0A, 4]) + code.encode()[:3].ljust(3) + b"\x01"


def test_audio_tracks_and_spanish_default():
    pmt = _pmt_with_audio(30610, [
        (0x1B, 0x00AB, b""),
        (0x06, 0x0050, bytes([0x6A, 2, 0x80, 0x44]) + _lang("eng")),
        (0x06, 0x0051, bytes([0x6A, 2, 0x80, 0x44]) + _lang("spa")),
        (0x03, 0x0052, _lang("deu")),
        (0x06, 0x0020, bytes([0x56, 2, 0x10, 0x02]) + _lang("spa")),  # teletexto: no es audio
    ])
    pat = _pat([(30610, 0x0402)])
    probe = parse_probe(_packet(0, pat, pusi=True) + _packet(0x0402, pmt, pusi=True), "1:0:1:7792:424:1:C00000:0:0:0:", "http://d/1")
    labels = [(t.label, t.codec) for t in probe.audio_tracks]
    assert labels == [("Inglés", "ac3"), ("Español", "ac3"), ("Alemán", "mp2")]
    assert probe.audio_default == 1  # español, aunque sea la segunda


def test_default_audio_without_spanish_is_first():
    pmt = _pmt_with_audio(1, [(0x1B, 0x00AB, b""), (0x0F, 0x0050, _lang("eng")), (0x0F, 0x0051, _lang("fra"))])
    probe = parse_probe(_packet(0, _pat([(1, 0x0100)]), pusi=True) + _packet(0x0100, pmt, pusi=True), "1:0:19:1:1:1:C00000:0:0:0:", "http://d/x")
    assert [t.label for t in probe.audio_tracks] == ["Inglés", "Francés"]
    assert probe.audio_default == 0


def test_h264_con_ac3_sin_idr_no_se_copia():
    pmt = _pmt_with_audio(1, [(0x1B, 0x00AB, b""), (0x06, 0x0050, bytes([0x6A, 2, 0x80, 0x44]) + _lang("spa"))])
    probe = parse_probe(_packet(0, _pat([(1, 0x0100)]), pusi=True) + _packet(0x0100, pmt, pusi=True), "1:0:19:1:1:1:C00000:0:0:0:", "http://d/x")
    assert probe.copyable is False  # el deco empieza a mitad de GOP: hay que transcodificar
    assert probe.direct is False  # AC-3 no lo decodifica el navegador


def test_h264_con_sps_e_idr_se_puede_copiar():
    pmt = _pmt_with_audio(1, [(0x1B, 0x00AB, b""), (0x0F, 0x0050, _lang("spa"))])
    data = (
        _packet(0, _pat([(1, 0x0100)]), pusi=True)
        + _packet(0x0100, pmt, pusi=True)
        + _packet(0x00AB, b"\x00\x00\x01\x67\x42\x00\x1e", pusi=True)
        + _packet(0x00AB, b"\x00\x00\x01\x65\x88\x84", pusi=True)
    )
    probe = parse_probe(data, "1:0:19:1:1:1:C00000:0:0:0:", "http://d/x")
    assert probe.copyable is True


def test_mpeg2_no_se_puede_copiar():
    pmt = _pmt_with_audio(1, [(0x02, 0x00AB, b""), (0x03, 0x0050, _lang("spa"))])
    probe = parse_probe(_packet(0, _pat([(1, 0x0100)]), pusi=True) + _packet(0x0100, pmt, pusi=True), "1:0:19:1:1:1:C00000:0:0:0:", "http://d/x")
    assert probe.copyable is False and probe.direct is False


def test_ffmpeg_copia_el_video_cuando_solo_hay_que_convertir_el_audio():
    probe = Probe(
        vcodec="h264", acodecs=("ac3",), direct=False, copyable=True, url="http://deco/1",
        audio_tracks=(AudioTrack(0, 0x50, "ac3", "spa", "Español"),), audio_default=0,
    )
    cmd = Streamer(Config()).command(probe, copy_video=True)
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert "libx264" not in cmd
    assert cmd[cmd.index("-c:a") + 1] == "aac"


def test_auto_desentrelaza_solo_los_canales_entrelazados():
    probe = Probe(vcodec="h264", acodecs=("mp3",), direct=False, url="http://deco/1")
    vf = Streamer(Config()).command(probe)[Streamer(Config()).command(probe).index("-vf") + 1]
    assert "yadif=deint=interlaced" in vf


def test_desentrelazado_desactivado_no_mete_filtro():
    cfg = Config(video_deinterlace="off")
    probe = Probe(vcodec="h264", acodecs=("mp3",), direct=False, url="http://deco/1")
    cmd = Streamer(cfg).command(probe)
    assert "yadif" not in cmd[cmd.index("-vf") + 1]
