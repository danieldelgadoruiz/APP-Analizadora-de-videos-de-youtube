"""
Prueba de integracion del flujo completo con un Groq simulado.
No consume API ni requiere clave: sirve para verificar que los fragmentos
se unen bien, que los tiempos son absolutos y que el analisis map-reduce funciona.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))

import audio_tools as audio
import groq_tools as gq

TMP = Path(__file__).parent / "_test_tmp"
CALLS = {"audio": 0, "chat": 0}


class FakeTranscriptions:
    def create(self, **kwargs):
        CALLS["audio"] += 1
        start = 0.0
        segments = []
        for i in range(3):
            segments.append(
                {"start": start, "end": start + 2.0, "text": f" frase {CALLS['audio']}-{i}."}
            )
            start += 2.0
        return SimpleNamespace(
            text=" ".join(s["text"] for s in segments).strip(),
            segments=segments,
            language="es",
        )


class FakeChat:
    def create(self, model, messages, **kwargs):
        CALLS["chat"] += 1
        user = messages[-1]["content"]
        size = len(user)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=f"## Resultado\n- recibidos {size} caracteres")
                )
            ]
        )


class FakeGroq:
    def __init__(self, api_key=None):
        self.audio = SimpleNamespace(transcriptions=FakeTranscriptions())
        self.chat = SimpleNamespace(completions=FakeChat())


def main():
    gq.Groq = FakeGroq  # type: ignore

    plan = audio.prepare(TMP / "tone300.mp3", TMP / "w5", max_bytes=400_000)
    print(f"plan: {plan.n_chunks} fragmentos")

    progress = []
    result = gq.transcribe_plan(
        api_key="fake",
        plan=plan,
        on_progress=lambda d, t, m: progress.append((d, t)),
        pause_between_chunks=0,
    )

    assert result.chunks_done == plan.n_chunks == CALLS["audio"]
    assert result.language == "es"
    assert result.text.count("frase") == plan.n_chunks * 3, result.text.count("frase")
    assert len(result.segments) == plan.n_chunks * 3

    # los tiempos deben ser crecientes y estar desplazados al audio original
    starts = [s.start for s in result.segments]
    assert starts == sorted(starts), "tiempos no crecientes"
    last_chunk_start = plan.chunks[-1].start
    assert starts[-1] >= last_chunk_start, (starts[-1], last_chunk_start)
    print(f"[OK] {len(result.segments)} segmentos unidos, ultimo inicio en "
          f"{starts[-1]:.1f}s (fragmento final empieza en {last_chunk_start:.1f}s)")

    srt = result.to_srt()
    assert srt.count("-->") == len(result.segments)
    print(f"[OK] SRT con {srt.count('-->')} entradas")

    # analisis corto -> una sola llamada
    CALLS["chat"] = 0
    short = gq.analyze_transcript("fake", "texto corto de prueba", "resume esto")
    assert CALLS["chat"] == 1 and "Resultado" in short
    print("[OK] analisis directo (1 llamada)")

    # analisis largo -> map-reduce
    CALLS["chat"] = 0
    long_text = "\n\n".join(f"Parrafo {i}. " + "contenido " * 200 for i in range(30))
    steps = []
    out = gq.analyze_transcript(
        "fake", long_text, "saca los puntos clave", map_chars=6000,
        on_progress=lambda d, t, m: steps.append(m),
    )
    assert CALLS["chat"] > 2, CALLS["chat"]
    assert "Resultado" in out
    print(f"[OK] analisis largo con map-reduce ({CALLS['chat']} llamadas, "
          f"{len(steps)} pasos de progreso)")

    assert progress and progress[-1][0] == progress[-1][1]
    print("\nFLUJO COMPLETO OK")


if __name__ == "__main__":
    main()
