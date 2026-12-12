"""
Transcriptor de audio/video con Groq + analisis con IA.

Ejecutar:  streamlit run app.py
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path

# --- Blindaje contra el error "'ascii' codec can't encode character ..." ------
# En Windows la salida estandar puede quedar en ascii/cp1252 y cualquier
# acento, ene o cedilla (ç) rompe la app. Forzamos UTF-8 siempre.
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

import streamlit as st

import audio_tools as audio
import groq_tools as gq

# Carga la API key desde un archivo .env junto a app.py (opcional)
try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parent / ".env")
except Exception:  # noqa: BLE001
    pass

st.set_page_config(
    page_title="Transcriptor IA",
    page_icon="🎧",
    layout="wide",
)

MAX_UPLOAD_MB = 2000
CHUNK_LIMIT_BYTES = 24 * 1024 * 1024  # margen de seguridad sobre los 25 MB de Groq

PRESETS = {
    "Resumen ejecutivo + puntos clave": (
        "Haz un resumen ejecutivo del audio. Incluye: contexto, los 5-8 puntos mas "
        "importantes, datos concretos (nombres, cifras, fechas) y una conclusion."
    ),
    "Actas de reunion (decisiones y tareas)": (
        "Convierte esta transcripcion en un acta de reunion: asistentes o roles mencionados, "
        "temas tratados, decisiones tomadas y una tabla de tareas con responsable y fecha si aparecen."
    ),
    "Apuntes de estudio": (
        "Convierte el audio en apuntes de estudio estructurados: conceptos clave definidos, "
        "explicaciones paso a paso, ejemplos y un cuestionario de 5 preguntas para autoevaluarme."
    ),
    "Ideas y citas textuales": (
        "Extrae las ideas principales y entre 8 y 12 citas textuales relevantes con su marca de tiempo."
    ),
    "Traducir y resumir": (
        "Traduce la transcripcion al ingles y despues entrega un resumen de 10 vinetas en espanol."
    ),
    "Personalizado": "",
}


# ---------------------------------------------------------------- estado


def init_state() -> None:
    defaults = {
        "work_dir": None,
        "plan": None,
        "source_label": "",
        "transcript": None,
        "analysis": "",
        "elapsed": 0.0,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def new_work_dir() -> Path:
    old = st.session_state.get("work_dir")
    if old and Path(old).exists():
        pass  # se reutiliza; los archivos se sobreescriben
        return Path(old)
    path = Path(tempfile.mkdtemp(prefix="transcriptor_"))
    st.session_state["work_dir"] = str(path)
    return path


ENV_PATH = Path(__file__).parent / ".env"
KEY_RE = re.compile(r"^gsk_[A-Za-z0-9]{20,}$")


def key_problem(key: str) -> str | None:
    """Devuelve un mensaje claro si la clave no puede funcionar, o None si esta bien."""
    key = (key or "").strip()
    if not key:
        return "Falta la API key de Groq. Pega la tuya en la barra lateral."

    if not key.isascii():
        raros = sorted({c for c in key if not c.isascii()})
        return (
            "La clave contiene caracteres que no son validos ("
            + ", ".join(raros)
            + "). Suele pasar al copiar y pegar. Borrala y copiala de nuevo desde "
            "console.groq.com/keys"
        )
    if any(c.isspace() for c in key):
        return "La clave tiene espacios o saltos de linea. Copiala de nuevo."
    if not KEY_RE.match(key):
        return (
            "Esta clave no tiene el formato esperado: debe empezar por «gsk_» y no "
            "llevar simbolos raros. Revisala en console.groq.com/keys"
        )
    return None


def saved_api_key() -> str:
    """Clave guardada: .env, luego st.secrets (nube), luego variable de entorno."""
    try:
        if ENV_PATH.exists():
            for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("GROQ_API_KEY"):
                    value = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if value:
                        return value
    except Exception:  # noqa: BLE001
        pass

    try:
        if "GROQ_API_KEY" in st.secrets:
            return str(st.secrets["GROQ_API_KEY"]).strip()
    except Exception:  # noqa: BLE001
        pass

    return os.environ.get("GROQ_API_KEY", "").strip()


def save_api_key(key: str) -> None:
    """Guarda la clave en .env para no tener que escribirla nunca mas."""
    key = (key or "").strip()
    problem = key_problem(key)
    if problem:
        raise ValueError(problem)

    lines: list[str] = []
    if ENV_PATH.exists():
        lines = [
            line
            for line in ENV_PATH.read_text(encoding="utf-8").splitlines()
            if not line.strip().startswith("GROQ_API_KEY")
        ]
    while lines and not lines[-1].strip():
        lines.pop()
    lines.append(f"GROQ_API_KEY={key}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["GROQ_API_KEY"] = key


init_state()


# ---------------------------------------------------------------- barra lateral

with st.sidebar:
    st.header("⚙️ Configuracion")

    stored = saved_api_key()
    if "api_key_input" not in st.session_state:
        st.session_state["api_key_input"] = stored

    api_key = st.text_input(
        "Groq API Key",
        key="api_key_input",
        type="password",
        help="Gratis en console.groq.com/keys",
    ).strip()

    key_issue = key_problem(api_key)

    if key_issue and api_key:
        st.error(key_issue)
    elif api_key and api_key == stored:
        st.caption("✅ Clave guardada en este equipo: no tendras que escribirla otra vez.")
    elif api_key:
        if st.button("💾 Guardar esta clave en este equipo", use_container_width=True):
            try:
                save_api_key(api_key)
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"No se pudo guardar la clave: {exc}")
    else:
        st.caption(
            "Pega tu clave para empezar. Si pulsas «Guardar», queda escrita en "
            "el archivo `.env` de la carpeta y no vuelves a escribirla nunca."
        )

    st.divider()
    st.subheader("Transcripcion")
    whisper_model = st.selectbox("Modelo de transcripcion", gq.WHISPER_MODELS, index=0)
    language_label = st.selectbox(
        "Idioma del audio",
        ["Espanol", "Ingles", "Portugues", "Auto-detectar"],
        index=0,
    )
    language = {
        "Espanol": "es",
        "Ingles": "en",
        "Portugues": "pt",
        "Auto-detectar": None,
    }[language_label]

    chunk_minutes = st.slider(
        "Duracion maxima de cada fragmento (min)",
        min_value=5,
        max_value=20,
        value=10,
        help="Solo se usa si el audio supera los 25 MB. Fragmentos de 10 min o menos dan la mejor calidad.",
    )

    st.divider()
    st.subheader("Analisis")
    chat_model = st.selectbox("Modelo de analisis", gq.CHAT_MODELS, index=0)

    st.divider()
    st.caption(
        f"Limite de subida: {MAX_UPLOAD_MB} MB · "
        f"fragmentos de maximo {audio.human_size(CHUNK_LIMIT_BYTES)}"
    )


# ---------------------------------------------------------------- encabezado

st.title("🎧 Transcriptor IA")
st.caption(
    "Sube un audio o pega un link de YouTube. La app lo trocea sola si pesa mas de 25 MB, "
    "transcribe todo y despues responde lo que le pidas sobre el contenido."
)

tab_file, tab_youtube = st.tabs(["📁 Subir archivo", "▶️ Link de YouTube"])

with tab_file:
    uploaded = st.file_uploader(
        "Arrastra tu audio o video",
        type=["mp3", "mp4", "m4a", "wav", "ogg", "opus", "webm", "flac", "aac", "mov", "mkv"],
        help="Hasta 2 GB. Acepta video tambien: se extrae solo el audio.",
    )
    start_file = st.button(
        "Transcribir archivo", type="primary", disabled=uploaded is None, key="btn_file"
    )

with tab_youtube:
    url = st.text_input(
        "URL del video",
        placeholder="https://www.youtube.com/watch?v=...",
        label_visibility="collapsed",
    )
    start_youtube = st.button(
        "Descargar y transcribir", type="primary", disabled=not url.strip(), key="btn_yt"
    )


# ---------------------------------------------------------------- pipeline


def run_pipeline(source: str, payload, work_dir: Path) -> None:
    """source: 'file' | 'youtube'. payload: UploadedFile o URL."""
    progress = st.progress(0, text="Iniciando...")
    log = st.status("Procesando...", expanded=True)
    started = time.time()

    try:
        # 1. obtener el audio original
        if source == "youtube":
            log.write("Descargando audio de YouTube...")
            progress.progress(5, text="Descargando de YouTube...")
            src_path = audio.download_youtube(payload, work_dir)
        else:
            log.write(f"Guardando «{payload.name}»...")
            progress.progress(5, text="Guardando archivo...")
            suffix = Path(payload.name).suffix or ".mp3"
            src_path = work_dir / f"original{suffix}"
            with open(src_path, "wb") as handle:
                handle.write(payload.getbuffer())

        original_size = src_path.stat().st_size
        log.write(f"Archivo original: {audio.human_size(original_size)}")

        # 2. normalizar / trocear
        def step(message: str) -> None:
            log.write(message)

        plan = audio.prepare(
            src_path,
            work_dir,
            max_bytes=CHUNK_LIMIT_BYTES,
            max_chunk_seconds=chunk_minutes * 60,
            on_step=step,
        )
        st.session_state["plan"] = plan

        log.write(
            f"Duracion: {audio.human_duration(plan.total_duration)} · "
            f"fragmentos a enviar: {plan.n_chunks}"
        )
        progress.progress(15, text=f"Audio listo: {plan.n_chunks} fragmento(s)")

        # 3. transcribir
        bar_base, bar_span = 15, 70

        def on_progress(done: int, total: int, message: str) -> None:
            ratio = done / max(1, total)
            progress.progress(
                int(bar_base + bar_span * ratio), text=f"{message} ({int(ratio * 100)}%)"
            )
            log.write(message)

        result = gq.transcribe_plan(
            api_key=api_key,
            plan=plan,
            model=whisper_model,
            language=language,
            on_progress=on_progress,
        )

        st.session_state["transcript"] = result
        st.session_state["analysis"] = ""
        st.session_state["elapsed"] = time.time() - started
        st.session_state["source_label"] = (
            payload.name if source == "file" else payload
        )

        progress.progress(100, text="Listo")
        log.update(label="Transcripcion completada", state="complete", expanded=False)
        st.rerun()

    except Exception as exc:  # noqa: BLE001
        log.update(label="Ocurrio un error", state="error", expanded=True)
        st.error(f"**Error:** {exc}")
        if isinstance(exc, (UnicodeEncodeError, UnicodeDecodeError)):
            st.info(
                "Casi siempre es un caracter raro dentro de la API key (una ç, una ñ, un "
                "espacio). Revisala en la barra lateral: si tiene algo asi, la app ahora "
                "lo avisa en rojo antes de empezar."
            )
        with st.expander("Detalles tecnicos"):
            st.code(traceback.format_exc())
        progress.empty()


if start_file and uploaded is not None:
    if key_issue:
        st.error(key_issue)
    else:
        run_pipeline("file", uploaded, new_work_dir())

if start_youtube and url.strip():
    if key_issue:
        st.error(key_issue)
    else:
        run_pipeline("youtube", url.strip(), new_work_dir())


# ---------------------------------------------------------------- resultados

result: gq.TranscriptResult | None = st.session_state.get("transcript")

if result and result.text:
    st.divider()
    st.subheader("📝 Transcripcion")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Duracion", audio.human_duration(result.duration))
    col2.metric("Palabras", f"{len(result.text.split()):,}".replace(",", "."))
    col3.metric("Fragmentos", f"{result.chunks_done}/{result.chunks_total}")
    col4.metric("Tiempo de proceso", f"{st.session_state.get('elapsed', 0):.0f} s")

    st.caption(f"Fuente: {st.session_state.get('source_label', '')}")

    view = st.radio(
        "Formato de salida",
        ["Texto plano", "Con marcas de tiempo", "Subtitulos SRT"],
        horizontal=True,
        label_visibility="collapsed",
    )
    has_times = bool(result.segments)
    if not has_times and view != "Texto plano":
        st.warning(
            "El modelo no devolvio marcas de tiempo en esta transcripcion, "
            "asi que solo se muestra el texto plano."
        )
        view = "Texto plano"

    if view == "Texto plano":
        content = result.text
    elif view == "Con marcas de tiempo":
        content = result.to_txt_with_times()
    else:
        content = result.to_srt()

    st.text_area(
        "Contenido",
        value=content,
        height=340,
        label_visibility="collapsed",
    )

    downloads = st.columns(3)
    stem = "transcripcion"
    downloads[0].download_button(
        "⬇️ Descargar TXT",
        data=result.text.encode("utf-8"),
        file_name=f"{stem}.txt",
        mime="text/plain",
        use_container_width=True,
    )
    downloads[1].download_button(
        "⬇️ Descargar SRT",
        data=result.to_srt().encode("utf-8"),
        file_name=f"{stem}.srt",
        mime="text/plain",
        use_container_width=True,
        disabled=not has_times,
    )
    downloads[2].download_button(
        "⬇️ Descargar con tiempos",
        data=result.to_txt_with_times().encode("utf-8"),
        file_name=f"{stem}_con_tiempos.txt",
        mime="text/plain",
        use_container_width=True,
        disabled=not has_times,
    )

    # ------------------------------------------------ analisis con IA
    st.divider()
    st.subheader("🧠 Analisis con IA")
    st.caption("Dile que quieres obtener del audio. Se aplica sobre la transcripcion completa.")

    preset = st.selectbox("Plantilla rapida", list(PRESETS.keys()), index=0)
    default_prompt = PRESETS[preset]
    user_prompt = st.text_area(
        "Tu pedido",
        value=default_prompt,
        height=110,
        placeholder="Ej: saca los puntos clave, las cifras mencionadas y 3 conclusiones.",
    )

    if st.button("Analizar transcripcion", type="primary"):
        if key_issue:
            st.error(key_issue)
        else:
            bar = st.progress(0, text="Analizando...")

            def on_analysis_progress(done: int, total: int, message: str) -> None:
                bar.progress(int(100 * done / max(1, total)), text=message)

            try:
                analysis = gq.analyze_transcript(
                    api_key=api_key,
                    transcript=result.text,
                    user_prompt=user_prompt,
                    model=chat_model,
                    on_progress=on_analysis_progress,
                )
                st.session_state["analysis"] = analysis
                bar.empty()
            except Exception as exc:  # noqa: BLE001
                bar.empty()
                st.error(f"**Error en el analisis:** {exc}")

    if st.session_state.get("analysis"):
        st.markdown(st.session_state["analysis"])
        st.download_button(
            "⬇️ Descargar analisis (Markdown)",
            data=st.session_state["analysis"].encode("utf-8"),
            file_name="analisis.md",
            mime="text/markdown",
        )

elif not result:
    st.info(
        "Todavia no hay transcripciones. Sube un archivo o pega un link de YouTube para empezar."
    )
