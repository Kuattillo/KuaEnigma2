"""Vídeo del deco al navegador: directo si el canal ya es H.264/AAC, y si no, por ffmpeg.

El deco manda el transporte completo del transpondedor (una PAT con todos los programas). Los canales SD de
Movistar+ van en MPEG-2, que un navegador no decodifica; los HD, en H.264. Aquí se mira el PMT del flujo y:
  - si es H.264 con audio AAC/MP3, se reenvía tal cual;
  - si no, se filtra el transporte a un solo programa (PAT reescrita, PMT y PIDs del canal) y se le pasa a
    ffmpeg, que convierte a H.264/AAC. Filtrar antes evita que ffmpeg se quede esperando los PMT de los
    otros quince programas del múltiplex.
"""

from __future__ import annotations

import base64
import logging
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .config import Config

log = logging.getLogger(__name__)

PROBE_BYTES = 1_500_000
PROBE_SECONDS = 6
CACHE_SECONDS = 900
VIDEO_H264 = 0x1B
AUDIO_OK = {0x0F, 0x03, 0x04}  # AAC, MPEG-1 audio (mp2/mp3)
NAMES = {
    0x01: "mpeg1", 0x02: "mpeg2", 0x1B: "h264", 0x24: "hevc", 0x10: "mpeg4",
    0x03: "mp2", 0x04: "mp3", 0x0F: "aac", 0x06: "privado", 0x81: "ac3", 0x87: "eac3",
}
CRC_TABLE: list[int] = []


def _crc_table() -> list[int]:
    if CRC_TABLE:
        return CRC_TABLE
    for i in range(256):
        crc = i << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
        CRC_TABLE.append(crc)
    return CRC_TABLE


def crc32_mpeg(data: bytes) -> int:
    table = _crc_table()
    crc = 0xFFFFFFFF
    for byte in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ table[((crc >> 24) ^ byte) & 0xFF]
    return crc


@dataclass
class AudioTrack:
    index: int
    pid: int
    codec: str
    lang: str
    label: str


LANGUAGE_NAMES = {
    "spa": "Español", "es": "Español", "esp": "Español",
    "eng": "Inglés", "en": "Inglés",
    "fra": "Francés", "fre": "Francés", "fr": "Francés",
    "deu": "Alemán", "ger": "Alemán", "de": "Alemán",
    "ita": "Italiano", "it": "Italiano",
    "por": "Portugués", "pt": "Portugués",
    "cat": "Català", "ca": "Català",
    "eus": "Euskera", "baq": "Euskera",
    "glg": "Galego", "gl": "Galego",
    "rus": "Ruso", "rus ": "Ruso",
    "ara": "Árabe", "zho": "Chino", "chi": "Chino",
    "jpn": "Japonés", "kor": "Coreano",
    "qaa": "Original", "qab": "Original", "und": "Sin idioma", "mul": "Varios",
}


@dataclass
class Probe:
    vcodec: str
    acodecs: tuple[str, ...]
    direct: bool
    sid: int = 0
    pmt_pid: int = 0
    es_pids: tuple[int, ...] = ()
    pcr_pid: int = 0
    pat: dict[int, int] = field(default_factory=dict)
    url: str = ""
    program_index: int = 1
    audio_tracks: tuple[AudioTrack, ...] = ()
    audio_default: int = 0
    copyable: bool = False  # H.264 con SPS+PPS+IDR al principio: se puede copiar sin recomprimir
    video_pid: int = 0


def service_id(ref: str) -> int:
    """El SID de una referencia Enigma2 (``1:0:1:7792:…`` -> 0x7792)."""
    parts = ref.split(":")
    try:
        return int(parts[3] or "0", 16)
    except (IndexError, ValueError):
        return 0


def _aligned(data: bytes) -> int:
    """Desplazamiento del primer paquete de 188 bytes (el flujo puede empezar a mitad de paquete)."""
    limit = min(len(data) - 188, 376)
    for off in range(max(limit, 0)):
        if data[off] == 0x47 and data[off + 188] == 0x47:
            return off
    return 0


def _sections(data: bytes, pid_wanted: int | None = None) -> list[tuple[int, bytes]]:
    """Secciones PSI completas (PAT/PMT), reensambladas aunque ocupen varios paquetes."""
    out: list[tuple[int, bytes]] = []
    pending: dict[int, bytearray] = {}
    start = _aligned(data)
    for i in range(start, len(data) - 187, 188):
        packet = data[i : i + 188]
        if packet[0] != 0x47:
            continue
        pid = ((packet[1] & 0x1F) << 8) | packet[2]
        if pid_wanted is not None and pid != pid_wanted:
            continue
        afc = (packet[3] >> 4) & 0x03
        if not afc & 0x01:  # sin payload
            continue
        pos = 4
        if afc & 0x02:  # campo de adaptación: saltarlo
            pos += 1 + packet[4]
        if pos >= 188:
            continue
        body = packet[pos:]
        if packet[1] & 0x40:  # empieza una sección
            pointer = body[0]
            pending[pid] = bytearray(body[1 + pointer :])
        elif pid in pending:
            pending[pid].extend(body)
        else:
            continue
        buf = pending.get(pid)
        while buf is not None and len(buf) >= 3:
            length = ((buf[1] & 0x0F) << 8) | buf[2]
            total = 3 + length
            if len(buf) < total:
                break
            out.append((pid, bytes(buf[:total])))
            del buf[:total]
    return out


def _parse_pat(section: bytes) -> dict[int, int]:
    """``{programa: pid del PMT}``."""
    if section[0] != 0x00:
        return {}
    length = ((section[1] & 0x0F) << 8) | section[2]
    body = section[8 : 3 + length - 4]
    out = {}
    for i in range(0, len(body) - 3, 4):
        program = (body[i] << 8) | body[i + 1]
        pid = ((body[i + 2] & 0x1F) << 8) | body[i + 3]
        if program:
            out[program] = pid
    return out


def _es_streams(section: bytes) -> list[dict[str, Any]]:
    """Flujos elementales del PMT con su idioma (descriptor ISO-639), en el orden del PMT."""
    length = ((section[1] & 0x0F) << 8) | section[2]
    body = section[8 : 3 + length - 4]
    if len(body) < 4:
        return []
    info_len = ((body[2] & 0x0F) << 8) | body[3]
    i = 4 + info_len
    out: list[dict[str, Any]] = []
    while i + 4 < len(body):
        stream_type = body[i]
        pid = ((body[i + 1] & 0x1F) << 8) | body[i + 2]
        es_len = ((body[i + 3] & 0x0F) << 8) | body[i + 4]
        lang = ""
        tags: set[int] = set()
        j, end = i + 5, min(i + 5 + es_len, len(body))
        while j + 1 < end:  # descriptores
            tag, size = body[j], body[j + 1]
            tags.add(tag)
            if tag == 0x0A and j + 4 <= end:  # ISO 639 language
                lang = body[j + 2 : j + 5].decode("ascii", "ignore").strip().lower()
            j += 2 + size
        out.append({"pid": pid, "type": stream_type, "lang": lang, "tags": tags})
        i += 5 + es_len
    return out


def _is_audio(stream: dict[str, Any]) -> bool:
    """Audio del PMT: tipos de audio normales, o 0x06 con descriptor AC-3/E-AC-3 (y no subtítulos ni teletexto)."""
    kind, tags = stream["type"], stream["tags"]
    if kind in (0x03, 0x04, 0x0F, 0x11, 0x81, 0x87):
        return True
    if kind == 0x06:
        return bool(tags & {0x6A, 0x7A, 0x81}) and not tags & {0x59, 0x56}
    return False


def _audio_tracks(section: bytes) -> tuple[AudioTrack, ...]:
    """Pistas de audio del programa, con idioma y una etiqueta legible."""
    tracks = []
    for stream in _es_streams(section):
        if _is_audio(stream):
            codec = NAMES.get(stream["type"], "audio")
            if stream["type"] == 0x06:
                codec = "ac3" if 0x6A in stream["tags"] else "eac3" if 0x7A in stream["tags"] else "privado"
            lang = stream["lang"]
            label = LANGUAGE_NAMES.get(lang, lang.upper() if lang else "Pista " + str(len(tracks) + 1))
            tracks.append(AudioTrack(index=len(tracks), pid=stream["pid"], codec=codec, lang=lang, label=label))
    return tuple(tracks)


def default_audio(tracks: tuple[AudioTrack, ...]) -> int:
    """La pista en español si la hay; si no, la primera."""
    for wanted in ("spa", "es", "esp", "es-"):
        for track in tracks:
            if track.lang == wanted:
                return track.index
    return 0 if tracks else 0


def _pmt_pids(section: bytes) -> tuple[int, int, tuple[int, ...], tuple[int, ...]]:
    """``(pid de PCR, pid de vídeo, tipos de vídeo, tipos de audio)`` de una sección PMT."""
    length = ((section[1] & 0x0F) << 8) | section[2]
    body = section[8 : 3 + length - 4]  # desde el PCR_PID hasta antes del CRC
    if len(body) < 4:
        return 0, 0, (), ()
    pcr_pid = ((body[0] & 0x1F) << 8) | body[1]
    info_len = ((body[2] & 0x0F) << 8) | body[3]
    i = 4 + info_len
    video_types: list[int] = []
    audio_types: list[int] = []
    video_pid = 0
    while i + 4 < len(body):
        stream_type = body[i]
        pid = ((body[i + 1] & 0x1F) << 8) | body[i + 2]
        es_len = ((body[i + 3] & 0x0F) << 8) | body[i + 4]
        if stream_type in (0x01, 0x02, 0x1B, 0x24, 0x10):
            video_types.append(stream_type)
            if not video_pid:
                video_pid = pid
        elif stream_type in (0x03, 0x04, 0x0F, 0x11, 0x81, 0x87):
            audio_types.append(stream_type)
        i += 5 + es_len
    return pcr_pid, video_pid, tuple(video_types), tuple(audio_types)


def _es_pids(section: bytes) -> tuple[int, ...]:
    length = ((section[1] & 0x0F) << 8) | section[2]
    body = section[8 : 3 + length - 4]
    if len(body) < 4:
        return ()
    info_len = ((body[2] & 0x0F) << 8) | body[3]
    i = 4 + info_len
    pids = []
    while i + 4 < len(body):
        pids.append(((body[i + 1] & 0x1F) << 8) | body[i + 2])
        i += 5 + (((body[i + 3] & 0x0F) << 8) | body[i + 4])
    return tuple(pids)


def _scrambled(data: bytes) -> bool:
    """¿El flujo viene cifrado? (bits de scrambling del transporte)"""
    for i in range(_aligned(data), len(data) - 187, 188):
        if data[i] != 0x47:
            continue
        if (data[i + 3] >> 6) & 0x03:
            return True
    return False


def _has_video(data: bytes, sid: int) -> bool:
    """¿Ya llegó el PMT del programa con su vídeo?"""
    pat: dict[int, int] = {}
    for _pid, section in _sections(data, 0):
        pat.update(_parse_pat(section))
    pmt = pat.get(sid) or next(iter(pat.values()), 0)
    if not pmt:
        return False
    return any(_pmt_pids(section)[2] for _pid, section in _sections(data, pmt))


def _video_payload(data: bytes, pid: int) -> bytes:
    """Carga útil concatenada del PID de vídeo, para buscar NAL units."""
    out = bytearray()
    start = _aligned(data)
    for i in range(start, len(data) - 187, 188):
        packet = data[i : i + 188]
        if packet[0] != 0x47 or (((packet[1] & 0x1F) << 8) | packet[2]) != pid:
            continue
        afc = (packet[3] >> 4) & 0x03
        pos = 4
        if afc & 0x02:
            pos += 1 + packet[4]
        if pos < 188 and packet[3] & 0x10:
            out += packet[pos:]
    return bytes(out)


def _clean_start(data: bytes, pid: int) -> bool:
    """¿Trae el flujo SPS y un IDR? Sin ellos un navegador no puede empezar a decodificar una copia."""
    payload = _video_payload(data, pid)
    sps = False
    i = 0
    while True:
        j = payload.find(b"\x00\x00\x01", i)
        if j < 0 or j + 3 >= len(payload):
            return False
        kind = payload[j + 3] & 0x1F
        if kind == 7:
            sps = True
        elif kind == 5 and sps:
            return True
        i = j + 3


class TransportFilter:
    """Deja pasar solo los paquetes del programa pedido y reescribe la PAT para que ffmpeg vea un único programa."""

    def __init__(self, probe: Probe) -> None:
        self.probe = probe
        self.keep = {probe.pmt_pid, probe.pcr_pid, *probe.es_pids}
        self.pat_packet = self._build_pat_packet()
        self.cc: dict[int, int] = {}
        self.since_pat = 99

    def _build_pat_packet(self) -> bytes:
        section = bytearray(b"\x00")  # table_id: PAT
        body = bytearray(b"\x00\x01\xc1\x00\x00")  # tsid, versión, sección, última
        body += bytes([(self.probe.sid >> 8) & 0xFF, self.probe.sid & 0xFF])
        body += bytes([0xE0 | ((self.probe.pmt_pid >> 8) & 0x1F), self.probe.pmt_pid & 0xFF])
        length = len(body) + 4
        section += bytes([0xB0 | ((length >> 8) & 0x0F), length & 0xFF])
        section += body
        section += crc32_mpeg(bytes(section)).to_bytes(4, "big")
        packet = bytearray([0x47, 0x40, 0x00, 0x10, 0x00])  # PID 0, PUSI, payload, pointer_field
        packet += section
        packet += b"\xFF" * (188 - len(packet))
        return bytes(packet)

    def _next_cc(self, pid: int) -> int:
        cc = (self.cc.get(pid, -1) + 1) & 0x0F
        self.cc[pid] = cc
        return cc

    def feed(self, data: bytes) -> bytes:
        out = bytearray()
        for i in range(0, len(data) - 187, 188):
            packet = data[i : i + 188]
            if packet[0] != 0x47:
                continue
            pid = ((packet[1] & 0x1F) << 8) | packet[2]
            if pid == 0:
                self.since_pat += 1
                if self.since_pat >= 40:
                    self.since_pat = 0
                    pat = bytearray(self.pat_packet)
                    pat[3] = (pat[3] & 0xF0) | self._next_cc(0)
                    out += pat
                continue
            if pid in self.keep:
                out += packet
        return bytes(out)


class Streamer:
    def __init__(self, config: Config) -> None:
        self.config = config
        self._cache: dict[str, tuple[float, Probe]] = {}
        self._lock = threading.Lock()

    # ---- sondeo del flujo
    def _auth(self) -> dict[str, str]:
        if not self.config.e2_user:
            return {}
        token = base64.b64encode(f"{self.config.e2_user}:{self.config.e2_password}".encode()).decode()
        return {"Authorization": "Basic " + token}

    def probe(self, urls: list[str], ref: str, force: bool = False) -> Probe:
        """Sondea las direcciones en orden (8002 descifra; 8001 es el plan B) y devuelve la primera que vale."""
        last_error: Exception | None = None
        for url in urls:
            try:
                probe = self._probe_one(url, ref, force)
            except RuntimeError as exc:
                last_error = exc
                continue
            if probe.pmt_pid and probe.es_pids:
                probe.url = probe.url or url
                return probe
            last_error = RuntimeError("el deco no entrega el canal en claro")
        raise RuntimeError(str(last_error) if last_error else "no se pudo leer el flujo del deco")

    def open_stream(self, urls: list[str], ref: str) -> tuple[Any, Probe, bytes]:
        """Abre el flujo una sola vez y lo sondea sobre la misma conexión (el deco no admite dos a la vez).

        Devuelve ``(respuesta, sondeo, primeros_bytes)``: quien llame debe cerrar la respuesta y reenviar esos
        bytes antes de seguir leyendo.
        """
        last_error: Exception | None = None
        for url in urls:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                response = opener.open(urllib.request.Request(url, headers=self._auth()), timeout=PROBE_SECONDS)
            except (OSError, urllib.error.URLError) as exc:
                last_error = RuntimeError(f"no se pudo leer el flujo del deco: {exc}")
                continue
            data = bytearray()
            try:
                deadline = time.time() + PROBE_SECONDS
                while len(data) < PROBE_BYTES and time.time() < deadline:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) >= 256_000 and _has_video(bytes(data), service_id(ref)):
                        break
            except (OSError, urllib.error.URLError) as exc:
                response.close()
                last_error = RuntimeError(f"no se pudo leer el flujo del deco: {exc}")
                continue
            if _scrambled(bytes(data)):
                response.close()
                last_error = RuntimeError("el deco entrega el canal cifrado por este puerto")
                continue
            probe = parse_probe(bytes(data), ref, url)
            if probe.pmt_pid and probe.es_pids:
                raw = bytes(data)
                return response, probe, raw[_aligned(raw):]
            response.close()
            last_error = RuntimeError("el deco no entrega este canal en claro")
        raise last_error or RuntimeError("no se pudo abrir el canal en el deco")

    # ---- ffmpeg
    @staticmethod
    def ffmpeg() -> str:
        return shutil.which("ffmpeg") or ""

    def command(self, probe: Probe, url: str | None = None, low: bool = False, audio: int | None = None,
                copy_video: bool = False, pipe_input: bool = False) -> list[str]:
        """ffmpeg que deja el canal en MPEG-TS que el navegador entiende.

        ``copy_video``: el vídeo ya es H.264 y se copia tal cual (calidad intacta y arranque casi inmediato);
        solo se recodifica el audio a AAC. ``pipe_input``: lee por la entrada estándar el flujo ya abierto
        contra el deco, para no abrir una segunda conexión.
        """
        ffmpeg = self.ffmpeg()
        deint = getattr(self.config, "video_deinterlace", "auto")
        pre = {
            "yadif": ["yadif=deint=all"],
            "bwdif": ["bwdif=deint=all"],
            "auto": ["yadif=deint=interlaced"],
        }.get(deint, [])
        scaler = getattr(self.config, "video_scaler", "lanczos")
        if copy_video:
            # el deco no repite SPS/PPS en cada IDR: se inyectan para que el decodificador del navegador arranque
            video = ["-c:v", "copy", "-bsf:v", "dump_extra"]
            audio_args = ["-c:a", "aac", "-b:a", "160k", "-ac", "2"]
        elif low:
            scale = "854:480:force_original_aspect_ratio=decrease,pad=854:480:(ow-iw)/2:(oh-ih)/2"
            video = [
                "-vf", ",".join(pre + ["scale=" + scale]),
                "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "1300k", "-maxrate", "1600k",
                "-bufsize", "3200k", "-tune", "zerolatency",
                "-profile:v", "main", "-pix_fmt", "yuv420p",
            ]
            audio_args = ["-c:a", "aac", "-b:a", "128k", "-ac", "2"]
        else:
            # sin reescalar hacia arriba: SD se queda en su tamaño (corrigiendo el aspecto anamórfico) y
            # 1080p se mantiene en 1080p. CRF en vez de bitrate fijo: más calidad por píxel.
            scale = "scale=iw*sar:ih,setsar=1,scale=w='min(1920,iw)':h='min(1080,ih)'"
            video = [
                "-vf", ",".join(pre + [scale]),
                "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "12M", "-bufsize", "24M",
                "-tune", "zerolatency", "-profile:v", "high", "-pix_fmt", "yuv420p",
            ]
            audio_args = ["-c:a", "aac", "-b:a", "160k", "-ac", "2"]
        source = "pipe:0" if pipe_input else (url or probe.url)
        track = audio if audio is not None and 0 <= audio < len(probe.audio_tracks) else probe.audio_default
        return [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-fflags", "+nobuffer+genpts", "-probesize", "200000", "-analyzeduration", "150000",
            "-i", source,
            "-map", "0:v:0?", "-map", f"0:a:{track}?",
            "-sws_flags", scaler + "+accurate_rnd+full_chroma_int",
            *video, *audio_args,
            "-muxdelay", "0", "-muxpreload", "0",
            "-f", "mpegts", "-flush_packets", "1", "pipe:1",
        ]

    def start_pipe(self, probe: Probe, response: Any, initial: bytes, low: bool = False,
                   audio: int | None = None, copy_video: bool = False) -> subprocess.Popen[bytes]:
        """Arranca ffmpeg alimentándolo con la conexión ya abierta al deco (sin reconectar)."""
        cmd = self.command(probe, low=low, audio=audio, copy_video=copy_video, pipe_input=True)
        process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None)

        def pump() -> None:
            try:
                if initial:
                    process.stdin.write(initial)  # type: ignore[union-attr]
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    process.stdin.write(chunk)  # type: ignore[union-attr]
            except (BrokenPipeError, OSError, ValueError):
                pass
            finally:
                try:
                    process.stdin.close()  # type: ignore[union-attr]
                except (OSError, ValueError):
                    pass
                try:
                    response.close()
                except OSError:
                    pass

        threading.Thread(target=pump, daemon=True, name="kua-deco").start()
        log.info("%s %s (%s/%s, audio %s)%s", "copiando vídeo de" if copy_video else "transcodificando",
                 probe.url.rsplit("/", 1)[-1][:42], probe.vcodec, ",".join(probe.acodecs),
                 audio if audio is not None else probe.audio_default, " mosaico" if low else "")
        return process

    def start_transcode(self, probe: Probe, url: str, low: bool = False, audio: int | None = None) -> subprocess.Popen[bytes]:
        log.info("transcodificando %s (%s/%s, audio %s)%s", url.rsplit("/", 1)[-1][:42], probe.vcodec, ",".join(probe.acodecs),
                 audio if audio is not None else probe.audio_default, " mosaico" if low else "")
        return subprocess.Popen(self.command(probe, url, low, audio), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=None)

    def start_file(self, url: str) -> subprocess.Popen[bytes]:
        """ffmpeg para una grabación: un solo programa, se coge el primer vídeo y audio."""
        ffmpeg = self.ffmpeg()
        cmd = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-probesize", "1000000", "-analyzeduration", "1000000",
            "-i", url,
            "-map", "0:v:0?", "-map", "0:a:0?",
            "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
            "-profile:v", "main", "-pix_fmt", "yuv420p", "-b:v", "2500k", "-maxrate", "3000k", "-bufsize", "6000k",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-f", "mpegts", "-flush_packets", "1", "pipe:1",
        ]
        log.info("transcodificando grabación %s", url.rsplit("/", 1)[-1][:50])
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=None)

    def info(self, ref: str) -> dict[str, Any]:
        with self._lock:
            hit = self._cache.get(ref)
        if not hit:
            return {}
        return {"vcodec": hit[1].vcodec, "acodecs": list(hit[1].acodecs), "direct": hit[1].direct}


def parse_probe(data: bytes, ref: str, url: str = "") -> Probe:
    """Sondeo de un trozo de transporte: qué programa es, qué códecs lleva y si el navegador puede con él."""
    sid = service_id(ref)
    pat: dict[int, int] = {}
    for _pid, section in _sections(data, 0):
        pat.update(_parse_pat(section))
    wanted = sid if sid in pat else next(iter(pat), 0)
    pmt_pid = pat.get(wanted, 0)
    pcr_pid = video_pid = 0
    video_types: tuple[int, ...] = ()
    audio_types: tuple[int, ...] = ()
    es_pids: tuple[int, ...] = ()
    tracks: tuple[AudioTrack, ...] = ()
    if pmt_pid:
        for _pid, section in _sections(data, pmt_pid):
            prog = (section[3] << 8) | section[4]
            pcr_pid, video_pid, video_types, audio_types = _pmt_pids(section)
            if video_types:
                wanted = prog  # el programa real del PMT (8002 renumera el canal como 1)
                es_pids = _es_pids(section)
                tracks = _audio_tracks(section)
                break
    vcodec = NAMES.get(video_types[0], "desconocido") if video_types else "desconocido"
    acodecs = tuple(NAMES.get(t, "otro") for t in audio_types) or ("ninguno",)
    direct = bool(video_types) and video_types[0] == VIDEO_H264 and bool(audio_types) and all(t == 0x0F for t in audio_types)
    copyable = bool(video_types) and video_types[0] == VIDEO_H264 and _clean_start(bytes(data), video_pid)
    probe = Probe(
        vcodec=vcodec, acodecs=acodecs, direct=direct, sid=wanted, pmt_pid=pmt_pid,
        es_pids=tuple(sorted(set(es_pids))), pcr_pid=pcr_pid, pat=pat, url=url,
        program_index=(list(pat).index(wanted) + 1 if wanted in pat else 1),
        audio_tracks=tracks, audio_default=default_audio(tracks), copyable=copyable, video_pid=video_pid,
    )
    log.info(
        "flujo %s: %s/%s (programa %d, %s)", url.rsplit("/", 1)[-1][:8], vcodec, ",".join(acodecs), wanted,
        "directo" if direct else ("copia de vídeo" if copyable else "transcodificar"),
    )
    return probe


def sanitize_ref(ref: str) -> bool:
    """Una referencia de servicio Enigma2: números hexadecimales separados por dos puntos."""
    return bool(re.fullmatch(r"[0-9A-Fa-f]{1,3}(?::[0-9A-Fa-f]{0,12}){5,12}:?", ref or ""))
