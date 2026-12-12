"""
Todo lo que habla con Groq:
  - transcripcion por fragmentos (Whisper) con reintentos
  - generacion de subtitulos SRT con tiempos absolutos
  - analisis del texto completo segun el prompt del usuario (map-reduce)
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from groq import Groq

from audio_tools import Chunk, Plan

# Modelos disponibles en Groq (a dia de hoy)
WHISPER_MODELS = [
    "whisper-large-v3-turbo",
    "whisper-large-v3",
]

CHAT_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "openai/gpt-oss-120b",
    "moonshotai/kimi-k2-instruct",
]


# ---------------------------------------------------------------- utilidades


def _is_retryable(error: Exception) -> bool:
    text = str(error).lower()
    status = getattr(error, "status_code", None)
    if status in (429, 500, 502, 503, 504):
        return True
    return any(k in text for k in ("rate limit", "429", "timeout", "overloaded", "temporarily"))


def _with_retries(func, attempts: int = 5, base_delay: float = 2.0, on_retry=None):
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt == attempts or not _is_retryable(exc):
                raise
            delay = base_delay * (2 ** (attempt - 1))
            if on_retry:
                on_retry(attempt, delay, exc)
            time.sleep(delay)
    raise last_error  # pragma: no cover


def srt_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


@dataclass
class Segment:
    start: float
    end: float
    text: str


@dataclass
class TranscriptResult:
    text: str = ""
    segments: list[Segment] = field(default_factory=list)
    language: str = ""
    duration: float = 0.0
    chunks_done: int = 0
    chunks_total: int = 0
    elapsed: float = 0.0

    def to_srt(self) -> str:
        lines = []
        for index, seg in enumerate(self.segments, start=1):
            lines.append(str(index))
            lines.append(f"{srt_timestamp(seg.start)} --> {srt_timestamp(seg.end)}")
            lines.append(seg.text.strip())
            lines.append("")
        return "\n".join(lines)

    def to_txt_with_times(self) -> str:
        lines = []
        for seg in self.segments:
            lines.append(f"[{srt_timestamp(seg.start)[:8]}] {seg.text.strip()}")
        return "\n".join(lines)


# ---------------------------------------------------------------- transcripcion


def _transcribe_one(
    client: Groq,
    path: Path,
    model: str,
    language: str | None,
    prompt: str | None,
) -> tuple[str, list[Segment], str]:
    with open(path, "rb") as handle:
        kwargs = {
            "file": handle,
            "model": model,
            "response_format": "verbose_json",
            "temperature": 0.0,
        }
        if language:
            kwargs["language"] = language
        if prompt:
            kwargs["prompt"] = prompt

        response = _with_retries(lambda: client.audio.transcriptions.create(**kwargs))

    text = (getattr(response, "text", "") or "").strip()

    raw_segments = getattr(response, "segments", None) or []
    segments: list[Segment] = []
    for item in raw_segments:
        if isinstance(item, dict):
            start, end, seg_text = item.get("start"), item.get("end"), item.get("text", "")
        else:
            start = getattr(item, "start", None)
            end = getattr(item, "end", None)
            seg_text = getattr(item, "text", "")
        if start is None or end is None:
            continue
        segments.append(Segment(start=float(start), end=float(end), text=str(seg_text)))

    detected = getattr(response, "language", "") or ""
    return text, segments, str(detected)


def transcribe_plan(
    api_key: str,
    plan: Plan,
    model: str = "whisper-large-v3-turbo",
    language: str | None = "es",
    prompt: str | None = None,
    pause_between_chunks: float = 1.0,
    on_progress=None,
) -> TranscriptResult:
    """
    Transcribe todos los fragmentos del plan y los une en un solo texto,
    ajustando los tiempos de cada fragmento a la linea temporal original.

    on_progress(hecho, total, mensaje) se llama despues de cada fragmento.
    """
    client = Groq(api_key=api_key)
    started = time.time()

    result = TranscriptResult(chunks_total=plan.n_chunks)
    all_segments: list[Segment] = []
    texts: list[str] = []
    context_tail = ""  # ultima frase, se pasa como prompt para dar continuidad

    for index, chunk in enumerate(plan.chunks):
        if on_progress:
            on_progress(index, plan.n_chunks, f"Transcribiendo fragmento {index + 1}/{plan.n_chunks}...")

        hint = None
        if context_tail:
            hint = f"Continuacion de una transcripcion. Texto anterior: ...{context_tail}"

        text, segments, detected = _transcribe_one(
            client=client,
            path=chunk.path,
            model=model,
            language=language,
            prompt=hint or prompt,
        )

        if detected and not result.language:
            result.language = detected
        if text:
            texts.append(text)
        for seg in segments:
            all_segments.append(
                Segment(start=seg.start + chunk.start, end=seg.end + chunk.start, text=seg.text)
            )
        context_tail = text[-200:] if text else context_tail
        result.chunks_done = index + 1

        if index < plan.n_chunks - 1 and pause_between_chunks:
            time.sleep(pause_between_chunks)

    result.text = "\n\n".join(texts).strip()
    result.segments = all_segments
    result.duration = plan.total_duration
    result.elapsed = time.time() - started
    if on_progress:
        on_progress(plan.n_chunks, plan.n_chunks, "Transcripcion completada.")
    return result


# ---------------------------------------------------------------- analisis

ANALYST_SYSTEM = """Eres un analista experto que trabaja sobre transcripciones de audio.
Reglas:
- Responde SIEMPRE en el mismo idioma en que esta escrito el pedido del usuario.
- Basate UNICAMENTE en el contenido de la transcripcion. Si algo no aparece, dilo.
- Usa Markdown con titulos, listas y negritas para que sea facil de leer.
- Cuando cites ideas clave, puedes incluir marcas de tiempo en formato [hh:mm:ss] si estan disponibles.
- Se concreto y evita relleno."""

SUMMARY_SYSTEM = """Resume el siguiente fragmento de una transcripcion en espanol.
Conserva TODOS los datos concretos: nombres, cifras, fechas, conclusiones, decisiones,
definiciones y ejemplos. Usa vinetas cortas. No agregues opiniones ni introduccion."""


def _split_text(text: str, max_chars: int) -> list[str]:
    """Divide el texto en bloques respetando parrafos y frases."""
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    current = ""
    for paragraph in text.split("\n\n"):
        candidate = (current + "\n\n" + paragraph).strip() if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            parts.append(current)
            current = ""
        # parrafo gigante: cortar por frases
        if len(paragraph) > max_chars:
            buffer = ""
            for sentence in paragraph.replace(". ", ".\n").split("\n"):
                if len(buffer) + len(sentence) + 1 > max_chars and buffer:
                    parts.append(buffer.strip())
                    buffer = ""
                buffer += sentence + " "
            if buffer.strip():
                current = buffer.strip()
        else:
            current = paragraph
    if current.strip():
        parts.append(current.strip())
    return [p for p in parts if p.strip()]


def _chat(client: Groq, model: str, system: str, user: str, max_tokens: int = 4000) -> str:
    response = _with_retries(
        lambda: client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.3,
            max_tokens=max_tokens,
        )
    )
    return (response.choices[0].message.content or "").strip()


def analyze_transcript(
    api_key: str,
    transcript: str,
    user_prompt: str,
    model: str = "llama-3.3-70b-versatile",
    map_chars: int = 45_000,
    on_progress=None,
) -> str:
    """
    Aplica el prompt del usuario a la transcripcion completa.

    Si el texto es muy largo, primero resume cada bloque (map) y luego
    responde el pedido usando esos resumenes (reduce), para no reventar
    el limite de contexto del modelo.
    """
    client = Groq(api_key=api_key)
    user_prompt = (user_prompt or "").strip() or (
        "Haz un resumen completo del audio, con los puntos mas importantes, "
        "conclusiones y acciones a tomar."
    )

    blocks = _split_text(transcript, map_chars)

    if len(blocks) == 1:
        if on_progress:
            on_progress(1, 1, "Analizando la transcripcion...")
        return _chat(
            client,
            model,
            ANALYST_SYSTEM,
            f"PEDIDO DEL USUARIO:\n{user_prompt}\n\nTRANSCRIPCION:\n{transcript}",
            max_tokens=6000,
        )

    notes: list[str] = []
    for index, block in enumerate(blocks):
        if on_progress:
            on_progress(index, len(blocks) + 1, f"Resumiendo bloque {index + 1}/{len(blocks)}...")
        note = _chat(
            client,
            model,
            SUMMARY_SYSTEM,
            f"Fragmento {index + 1} de {len(blocks)}:\n\n{block}",
            max_tokens=1500,
        )
        notes.append(f"### Fragmento {index + 1}\n{note}")

    if on_progress:
        on_progress(len(blocks), len(blocks) + 1, "Redactando respuesta final...")

    joined = "\n\n".join(notes)
    return _chat(
        client,
        model,
        ANALYST_SYSTEM,
        "PEDIDO DEL USUARIO:\n"
        f"{user_prompt}\n\n"
        "El audio era demasiado largo, asi que aqui tienes las notas parciales "
        f"extraidas de cada bloque, en orden cronologico:\n\n{joined}",
        max_tokens=6000,
    )
