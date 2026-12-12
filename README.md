# 🎧 Transcriptor IA

Aplicación de escritorio con interfaz web para **transcribir audios largos sin preocuparte por el límite de 25 MB** y luego **pedirle a la IA lo que quieras sobre el contenido** (resumen, puntos clave, actas, apuntes...).

Resuelve los dos problemas del script original:

| Problema del script | Solución en esta app |
|---|---|
| Había que descargar el MP3 a mano y escribir la ruta | Subes el archivo arrastrándolo **o pegas el link de YouTube** y la app descarga solo el audio |
| Si pesaba más de 25 MB, Groq rechazaba la petición | El audio se normaliza y se **trocea automáticamente** en fragmentos por debajo del límite; luego se unen las transcripciones en un solo texto |

---

## 0. Cómo abrir la aplicación (lo de cada día)

1. Abre la carpeta **`transcriptor`**.
2. Haz **doble clic en `run.bat`**.
3. Se abre una **ventana negra** y, a los pocos segundos, el navegador con la app en `http://localhost:8501`.

**No cierres la ventana negra mientras uses la app**: es el motor. Para apagar la aplicación, cierra esa ventana (o pulsa `Ctrl+C` dentro).

> La primera vez que la abras en un equipo puede tardar unos minutos instalando librerías. A partir de ahí arranca en 3-5 segundos.

Si quieres un acceso directo en el escritorio: clic derecho sobre `run.bat` → **Enviar a** → **Escritorio (crear acceso directo)**.

---

## 1. Instalación (una sola vez)

1. Ten **Python 3.10 o superior** instalado. Si no lo tienes: https://www.python.org/downloads/
   (marca la casilla **"Add python.exe to PATH"** durante la instalación).
2. Consigue una **API key gratuita** de Groq: https://console.groq.com/keys
3. Haz doble clic en **`run.bat`**.

La primera vez crea un entorno virtual, instala las dependencias y abre la app en el navegador. Las siguientes veces arranca en segundos.

> No hace falta instalar ffmpeg por separado: se usa el binario portable que trae `imageio-ffmpeg`.

### Alternativa manual

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Para no escribir la clave cada vez, copia `.env.example` como `.env` y pega tu clave dentro.

---

## 2. Cómo se usa

1. Pega tu **API key** en la barra lateral y pulsa **💾 Guardar esta clave en este equipo**. Solo hace falta una vez.
2. Elige el origen:
   - **📁 Subir archivo** → arrastra un MP3, MP4, M4A, WAV, OGG, WEBM... (también acepta video, se extrae el audio).
   - **▶️ Link de YouTube** → pega la URL y pulsa *Descargar y transcribir*.
3. Pulsa el botón y espera. Verás el progreso fragmento a fragmento.
4. Al terminar puedes ver y descargar la transcripción en tres formatos: **TXT**, **SRT** (subtítulos) o **con marcas de tiempo**.
5. En **🧠 Análisis con IA** elige una plantilla o escribe tu propio prompt ("saca los puntos clave y las cifras", "hazme un acta de reunión", "conviértelo en apuntes de estudio"...). La respuesta se genera sobre la transcripción completa y se puede descargar en Markdown.

### La clave se guarda una sola vez

Al pulsar **💾 Guardar esta clave en este equipo**, la clave se escribe en el archivo `.env` que está junto a `app.py`:

```
GROQ_API_KEY=gsk_tu_clave_real
```

Desde ese momento la app la lee sola al arrancar: el campo aparece ya relleno y con el aviso **✅ Clave guardada en este equipo**. No tienes que volver a escribirla ni al subir otro archivo ni al cerrar y abrir la aplicación.

Detalles:

- También puedes editar `.env` a mano con el Bloc de notas; es un archivo de texto normal.
- `.env` está incluido en `.gitignore`, así que **no se sube** si algún día publicas el proyecto en GitHub.
- Si compartes la carpeta con alguien, borra la línea `GROQ_API_KEY=...` antes de enviarla.
- Nunca conviene escribir la clave directamente dentro de `app.py`: si ese archivo se comparte o se sube a un repositorio, la clave queda expuesta y cualquiera puede gastar tu cuota.

---

## 3. Cómo funciona por dentro

```
audio original (cualquier formato)
        │
        ▼
 ffmpeg → MP3 mono 16 kHz 64 kbps     (~0.5 MB por minuto)
        │
        ├─ ¿cabe en 24 MB y dura ≤ el máximo elegido?  → 1 solo fragmento
        │
        └─ si no → se detectan los silencios y se corta ahí
                    (nunca a mitad de palabra), fragmentos ≤ 24 MB
        │
        ▼
 Whisper en Groq (un request por fragmento, con reintentos)
        │
        ▼
 se unen los textos y se suman los tiempos de cada fragmento
        │
        ├─ TXT / SRT / TXT con tiempos
        │
        ▼
 LLM en Groq con tu prompt  →  respuesta final en Markdown
        │
        └─ si la transcripción es enorme → resume por bloques (map)
                                            y luego responde (reduce)
```

**Detalles que resuelven casos reales:**

- **Corte en silencios**: en vez de cortar cada 10 minutos a ciegas, se analiza el audio con `silencedetect` y el corte se mueve al silencio más cercano (hasta ±45 s). Así no se pierden palabras a mitad de frase.
- **Continuidad entre fragmentos**: a cada fragmento se le pasa como contexto el final del anterior, para que Whisper no "reinvente" nombres ni signos de puntuación.
- **Reintentos con backoff**: si Groq responde 429 (límite de peticiones) o 5xx, se espera y se reintenta hasta 5 veces en lugar de romper todo.
- **Tiempos absolutos**: los tiempos que devuelve Whisper son relativos a cada fragmento; se les suma el segundo de inicio para que el SRT sea correcto en todo el video.
- **Transcripciones gigantes**: si el texto supera ~45 000 caracteres se resume por bloques y el prompt del usuario se aplica sobre esos resúmenes (map-reduce), así no se excede el contexto del modelo.

---

## 4. Límites que conviene conocer

- **Groq gratis**: unos 7 200 segundos de audio por hora y ~20 peticiones por minuto. Un audio de 2 horas consume casi todo el cupo de la hora; si aparece un error 429, espera unos minutos.
- Cada fragmento va por separado, así que un audio de 3 horas son ~18 peticiones: la app las hace en serie para no pasarse del límite por minuto.
- El modelo de análisis tiene contexto de 128k tokens; con la estrategia map-reduce no importa la duración del audio.

---

## 5. Estructura del proyecto

| Archivo | Qué hace |
|---|---|
| `app.py` | Interfaz Streamlit: subida, progreso, resultados, análisis |
| `audio_tools.py` | ffmpeg, normalización, detección de silencios, troceado, descarga de YouTube |
| `groq_tools.py` | Transcripción con reintentos, SRT, análisis map-reduce |
| `test_audio.py` | Pruebas del motor de audio (no necesitan API key) |
| `test_pipeline.py` | Prueba del flujo completo con Groq simulado |
| `run.bat` | Lanzador para Windows |
| `.env` | Tu API key guardada (no se comparte) |
| `.gitignore` | Evita subir `.env` y `.venv` a un repositorio |
| `packages.txt` | Dependencias del sistema para despliegue en la nube |
| `.streamlit/config.toml` | Tema y límite de subida (2 GB) |

