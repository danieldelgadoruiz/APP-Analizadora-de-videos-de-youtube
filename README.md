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

Para comprobar que el troceado funciona en tu máquina:

```bash
python test_audio.py
```

---

## 6. Problemas frecuentes

**`ffmpeg no disponible`** → ejecuta `pip install imageio-ffmpeg` dentro del entorno.

**Error 413 / "file too large"** → baja el slider de duración máxima de fragmento; el límite por fragmento está fijado en 24 MB (margen sobre los 25 MB de Groq).

**YouTube falla con "Sign in to confirm you're not a bot"** → actualiza el descargador: `pip install -U yt-dlp`. Si persiste, descarga el audio con otra herramienta y súbelo como archivo.

**La transcripción tarda mucho** → es normal: Whisper procesa en tiempo real aproximado. Un audio de 1 hora tarda unos 2-4 minutos repartidos en fragmentos.

**El análisis dice que falta información** → revisa que el prompt esté en el idioma en que quieres la respuesta y que la transcripción se haya completado (mira el contador de fragmentos).

**`'ascii' codec can't encode character ...`** → casi siempre es un **carácter extraño dentro de la API key** (una `ç`, una `ñ`, un espacio o un salto de línea que se coló al copiar). La clave viaja en una cabecera HTTP, que solo admite ASCII. La app ahora lo detecta y lo avisa en rojo antes de empezar; borra la clave, cópiala de nuevo desde console.groq.com/keys y vuelve a guardarla.

---

## 7. Compartir la app con otra persona

### Opción A — enviar la carpeta (más rápido)

Envía la carpeta **sin** `.venv` y **sin** `.env` (ese lleva tu clave). En el otro equipo:

1. Instalar Python 3.10 o superior desde python.org, marcando **"Add python.exe to PATH"**.
2. Doble clic en `run.bat`. La primera vez crea el entorno e instala dependencias (necesita internet, ~2-3 minutos).
3. Pegar **su propia** API key de Groq y pulsar 💾 Guardar.

O sea: sí necesita Python instalado y conexión a internet la primera vez. No necesita instalar ffmpeg ni nada más.

### Opción B — publicarla con un link (sin que nadie instale nada)

**Streamlit Community Cloud**, gratis:

1. Sube el proyecto a un repositorio de GitHub (el `.gitignore` ya excluye `.env`).
2. En share.streamlit.io crea una app apuntando a `app.py`.
3. En *Settings → Secrets* escribe:
   ```toml
   GROQ_API_KEY = "gsk_tu_clave"
   ```
   La app ya lee `st.secrets` automáticamente.

Así cualquiera abre el link desde el navegador. Pero **cuidado**: la clave sería la tuya y el consumo corre por tu cuenta; además el link sería público salvo que restrinjas el acceso. Para uso compartido serio, lo sano es que cada persona use su propia clave.

### Opción C — un `.exe` sin Python

Se puede empaquetar con PyInstaller, pero Streamlit necesita abrir un servidor local y el resultado pesa cientos de MB y da problemas con ffmpeg. Para este caso no compensa frente a la opción A.

### Sobre el NAS (Synology DS218j)

El DS218j **no puede** ejecutar esta app: su procesador es ARM y Synology no ofrece Docker/Container Manager para ese modelo; además tiene 512 MB de RAM, insuficiente para Streamlit (necesita compilar `pyarrow` sin ruedas precompiladas para ARMv7). Opciones reales:

- Usar el NAS solo como **almacenamiento** de los audios y correr la app en el PC.
- Publicarla en Streamlit Cloud (opción B) y olvidarse del NAS para esto.
- Si algún día tienes un NAS con Docker (modelos `+` o x86), se puede dockerizar sin cambiar el código.

---

## 8. Subir el proyecto a GitHub

El repositorio ya está inicializado en esta carpeta y con los 12 archivos preparados.
`.env` (tu clave) y `.venv` quedan **excluidos** por `.gitignore`: no se suben.

### Antes de nada: identidad

Solo si vas a usar la línea de comandos (GitHub Desktop la configura sola al
iniciar sesión). Git necesita saber quién firma los commits, una única vez:

```bash
git config --global user.name "Tu Nombre"
git config --global user.email "tu-correo@ejemplo.com"
```

### Opción A — GitHub Desktop (la más fácil)

1. Instala **GitHub Desktop** (desktop.github.com) e inicia sesión.
2. *File → Add local repository* → elige la carpeta `transcriptor`.
3. Arriba verás «No local changes» o los cambios; escribe un mensaje y pulsa **Commit to main**.
4. Pulsa **Publish repository**. Desmarca «Keep this code private» si quieres que sea público.

No hay que lidiar con tokens ni contraseñas.

### Opción B — línea de comandos

```bash
git commit -m "Transcriptor IA: transcripcion por fragmentos y analisis con LLM"
git remote add origin https://github.com/TU-USUARIO/transcriptor.git
git push -u origin main
```

Al hacer `push` te pedirá usuario y **token** (no la contraseña): se genera en
GitHub → *Settings → Developer settings → Personal access tokens → Tokens (classic)*,
con permiso `repo`.

### Opción C — desde la web

Crea el repositorio vacío en github.com y usa **Add file → Upload files**,
arrastrando todos los archivos **incluida la carpeta `.streamlit`**.

---

## 9. ¿Se puede usar en línea sin instalarla?

**Sí, pero GitHub por sí solo no la ejecuta.** GitHub es un almacén de código:
guarda los archivos y su historial, pero no corre Python. (GitHub Pages tampoco
sirve: solo publica HTML estático.)

Para tener la app en un link y usarla desde cualquier dispositivo hace falta un
servicio que **ejecute** Python. El más directo para este proyecto es
**Streamlit Community Cloud**, que se conecta a tu repositorio de GitHub:

1. Entra en share.streamlit.io con tu cuenta de GitHub.
2. *New app* → elige el repositorio, la rama `main` y el archivo `app.py`.
3. En *Advanced settings → Secrets* pega:
   ```toml
   GROQ_API_KEY = "gsk_tu_clave"
   ```
   (la app ya lee `st.secrets`, no hay que tocar código).
4. *Deploy*. En un par de minutos tendrás una URL tipo
   `https://tu-app.streamlit.app` que funciona en cualquier navegador.

### Lo que conviene saber antes de publicarla

| Tema | Qué implica |
|---|---|
| **Clave** | Si pones la tuya en Secrets, todo el que entre gasta tu cuota de Groq. Si no la pones, cada visitante pega la suya. |
| **Privacidad** | Por defecto la app es pública. En *Settings* puedes limitar quién entra. |
| **Subidas** | El plan gratuito limita el tamaño por archivo (bastante menos que los 2 GB locales). Para audios enormes, mejor en local. |
| **RAM** | ~1 GB en el plan gratuito. Suficiente para audios de varias horas, justo si se suben varios a la vez. |
| **Inactividad** | La app se duerme tras un rato sin uso; la primera visita tarda unos segundos en despertar. |
| **YouTube** | Desde servidores en la nube, YouTube suele bloquear la descarga («confirm you're not a bot»). La subida de archivo sí funciona. |

Alternativas equivalentes: **Render**, **Railway**, **Hugging Face Spaces** o
**Fly.io**. Todas ejecutan Python y aceptan el mismo repositorio.
