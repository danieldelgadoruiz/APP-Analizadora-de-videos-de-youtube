"""
Manejo de audio: descarga desde YouTube, normalizacion y troceado.

Objetivo: que cualquier audio (de 3 minutos o de 4 horas) termine en
fragmentos que NO superen el limite de 25 MB de la API de Groq.

Estrategia:
  1. Se normaliza todo a MP3 mono 16 kHz 64 kbps  -> ~0.48 MB por minuto.
  2. Si el resultado pesa menos que el limite, se manda tal cual (1 solo trozo).
  3. Si pesa mas, se calcula cuantos trozos hacen falta y se corta
     preferentemente en los silencios, para no partir palabras a la mitad.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- ffmpeg


_FFMPEG_CACHE: str | None = None


def ffmpeg_exe() -> str:
    """Devuelve la ruta de ffmpeg. Usa el del sistema o el binario de imageio-ffmpeg."""
    global _FFMPEG_CACHE
    if _FFMPEG_CACHE:
        return _FFMPEG_CACHE

    exe = shutil.which("ffmpeg")
    if exe:
        _FFMPEG_CACHE = exe
        return exe

    try:
        import imageio_ffmpeg

        _FFMPEG_CACHE = imageio_ffmpeg.get_ffmpeg_exe()
        return _FFMPEG_CACHE
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "No se encontro ffmpeg. Instala la dependencia con:\n"
            "    pip install imageio-ffmpeg"
        ) from exc


def _ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    # encoding explicito: en Windows la codificacion por defecto puede ser ascii
    # y reventar con acentos, enes o cedillas (por ejemplo "ç").
    return subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


# ---------------------------------------------------------------- metadatos


def duration_seconds(path: str | Path) -> float:
    """Duracion en segundos leyendo la salida de `ffmpeg -i`."""
    proc = _ffmpeg(["-i", str(path)])
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if not match:
        return 0.0
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def human_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h} h {m:02d} min {s:02d} s"
    if m:
        return f"{m} min {s:02d} s"
    return f"{s} s"


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


# ---------------------------------------------------------------- conversion


def normalize(src: str | Path, out_dir: str | Path) -> Path:
    """Convierte a MP3 mono 16 kHz 64 kbps (formato ideal para Whisper)."""
    src, out_dir = Path(src), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / "audio_normalizado.mp3"

    proc = _ffmpeg(
        [
            "-y",
            "-i",
            str(src),
            "-vn",  # sin video
            "-ac",
            "1",  # mono
            "-ar",
            "16000",  # 16 kHz
            "-c:a",
            "libmp3lame",
            "-b:a",
            "64k",
            str(dst),
        ]
    )
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError(f"No se pudo convertir el audio.\n{proc.stderr[-800:]}")
    return dst


# ---------------------------------------------------------------- silencios


def detect_silences(path: str | Path, noise_db: int = -30, min_len: float = 0.6) -> list[float]:
    """Devuelve los puntos medios (segundos) de los silencios detectados."""
    proc = _ffmpeg(
        [
            "-i",
            str(path),
            "-af",
            f"silencedetect=noise={noise_db}dB:d={min_len}",
            "-f",
            "null",
            "-",
        ]
    )
    log = proc.stderr or ""
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?\d+(?:\.\d+)?)", log)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?\d+(?:\.\d+)?)", log)]
    points = []
    for start, end in zip(starts, ends):
        if end > start >= 0:
            points.append((start + end) / 2)
    return sorted(points)


def _plan_cuts(
    duration: float,
    n_parts: int,
    silence_points: list[float],
    tolerance: float,
) -> list[float]:
    """Elige n_parts-1 puntos de corte, pegados al silencio mas cercano si lo hay."""
    if n_parts <= 1:
        return []

    ideal = [duration * i / n_parts for i in range(1, n_parts)]
    cuts: list[float] = []
    for target in ideal:
        candidates = [p for p in silence_points if abs(p - target) <= tolerance]
        cut = min(candidates, key=lambda p: abs(p - target)) if candidates else target
        # garantizar orden y separacion minima
        if cuts and cut <= cuts[-1] + 1.0:
            cut = cuts[-1] + 1.0
        if cut >= duration - 1.0:
            cut = duration - 1.0
        cuts.append(cut)

    # eliminar duplicados que hayan quedado pegados
    deduped: list[float] = []
    for cut in cuts:
        if not deduped or cut > deduped[-1] + 1.0:
            deduped.append(cut)
    return deduped


@dataclass
class Chunk:
    path: Path
    start: float  # segundo de inicio dentro del audio original
    duration: float = 0.0

    @property
    def size(self) -> int:
        return self.path.stat().st_size

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class Plan:
    chunks: list[Chunk] = field(default_factory=list)
    total_duration: float = 0.0
    total_size: int = 0
    was_split: bool = False

    @property
    def n_chunks(self) -> int:
        return len(self.chunks)


def _cut(src: Path, start: float, length: float, dst: Path) -> None:
    proc = _ffmpeg(
        [
            "-y",
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{length:.3f}",
            "-i",
            str(src),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "64k",
            str(dst),
        ]
    )
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError(f"Fallo al cortar el audio en {start:.1f}s.\n{proc.stderr[-500:]}")


def prepare(
    src: str | Path,
    work_dir: str | Path,
    max_bytes: int = 24 * 1024 * 1024,
    max_chunk_seconds: int = 600,
    on_step=None,
) -> Plan:
    """
    Normaliza y, si hace falta, trocea el audio.

    max_bytes: limite duro por fragmento (24 MB deja margen sobre los 25 MB de Groq).
    max_chunk_seconds: ningun fragmento durara mas de esto (10 min por defecto).
    """
    src, work_dir = Path(src), Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    if on_step:
        on_step("Convirtiendo y normalizando el audio...")
    normalized = normalize(src, work_dir)
    total_size = normalized.stat().st_size
    duration = duration_seconds(normalized)

    # cuantos trozos necesitamos: por tamano y por duracion maxima
    n_by_size = math.ceil(total_size / max_bytes) if total_size > max_bytes else 1
    n_by_duration = math.ceil(duration / max_chunk_seconds) if duration > max_chunk_seconds else 1
    n_parts = max(n_by_size, n_by_duration)

    if n_parts <= 1 or duration <= 0:
        return Plan(
            chunks=[Chunk(path=normalized, start=0.0, duration=duration)],
            total_duration=duration,
            total_size=total_size,
            was_split=False,
        )

    if on_step:
        on_step(f"Audio de {human_size(total_size)}: se dividira en {n_parts} fragmentos...")
        on_step("Buscando silencios para cortar sin partir palabras...")
    silences = detect_silences(normalized)

    tolerance = min(45.0, max(3.0, duration / n_parts * 0.2))
    cuts = _plan_cuts(duration, n_parts, silences, tolerance)
    bounds = [0.0] + cuts + [duration]

    chunks_dir = work_dir / "fragmentos"
    chunks_dir.mkdir(exist_ok=True)
    chunks: list[Chunk] = []
    for index in range(len(bounds) - 1):
        start = bounds[index]
        length = bounds[index + 1] - start
        if length <= 0.5:
            continue
        dst = chunks_dir / f"fragmento_{index:03d}.mp3"
        if on_step:
            on_step(f"Creando fragmento {index + 1}/{len(bounds) - 1}...")
        _cut(normalized, start, length, dst)
        chunks.append(Chunk(path=dst, start=start, duration=length))

    return Plan(
        chunks=chunks,
        total_duration=duration,
        total_size=total_size,
        was_split=True,
    )


# ---------------------------------------------------------------- youtube


class _SilentLogger:
    """Absorbe la salida de yt-dlp: en consolas con codificacion limitada,
    imprimir titulos con acentos (ç, ñ, ã) rompe el proceso."""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def download_youtube(url: str, work_dir: str | Path) -> Path:
    """Descarga solo el audio de un video de YouTube (sin ffmpeg externo)."""
    from yt_dlp import YoutubeDL

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    options = {
        "format": "bestaudio/best",
        "outtmpl": str(work_dir / "youtube.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "restrictfilenames": True,
        "logger": _SilentLogger(),
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        path = Path(ydl.prepare_filename(info))

    if not path.exists():
        candidates = [p for p in work_dir.glob("youtube.*") if p.is_file()]
        if not candidates:
            raise RuntimeError("La descarga de YouTube no genero ningun archivo.")
        path = candidates[0]
    return path
