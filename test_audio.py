"""Pruebas del motor de audio (no necesita API key)."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import audio_tools as audio

TMP = Path(__file__).parent / "_test_tmp"
TMP.mkdir(exist_ok=True)
FF = audio.ffmpeg_exe()
print("ffmpeg:", FF)


def make_tone(path: Path, seconds: int, with_silence: bool = False) -> Path:
    if with_silence:
        # 5 s de tono + 3 s de silencio, en bucle
        expr = f"sine=frequency=440:duration={seconds}"
        filt = "volume=1.0"
        args = ["-f", "lavfi", "-i", expr]
        if with_silence:
            args = ["-f", "lavfi", "-i", expr, "-af",
                    "volume='if(lt(mod(t,8),5),1,0)':eval=frame"]
    else:
        args = ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", *args,
                    "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "64k",
                    str(path)], check=True)
    return path


def test_duration():
    p = make_tone(TMP / "tone300.mp3", 300)
    d = audio.duration_seconds(p)
    assert 295 <= d <= 305, d
    print(f"[OK] duracion detectada: {d:.1f}s -> {audio.human_duration(d)}")


def test_no_split():
    p = TMP / "tone300.mp3"
    plan = audio.prepare(p, TMP / "w1", max_bytes=24 * 1024 * 1024)
    assert plan.n_chunks == 1 and not plan.was_split
    assert plan.chunks[0].size <= 24 * 1024 * 1024
    print(f"[OK] sin division: 1 fragmento de {audio.human_size(plan.chunks[0].size)}")


def test_split_by_size():
    p = TMP / "tone300.mp3"
    limit = 400_000
    plan = audio.prepare(p, TMP / "w2", max_bytes=limit, max_chunk_seconds=600)
    assert plan.n_chunks >= 6, plan.n_chunks
    assert plan.was_split
    total = 0.0
    prev_end = -1
    for c in plan.chunks:
        assert c.size <= limit, (c.path.name, c.size)
        assert c.start >= prev_end - 0.01, (c.start, prev_end)
        prev_end = c.end
        total += c.duration
    assert abs(total - plan.total_duration) < 2, (total, plan.total_duration)
    print(f"[OK] dividido en {plan.n_chunks} fragmentos, "
          f"max {audio.human_size(max(c.size for c in plan.chunks))}, "
          f"cubren {total:.1f}s de {plan.total_duration:.1f}s")


def test_split_by_duration():
    p = TMP / "tone300.mp3"
    plan = audio.prepare(p, TMP / "w3", max_bytes=24 * 1024 * 1024, max_chunk_seconds=60)
    assert plan.n_chunks == 5, plan.n_chunks
    for c in plan.chunks:
        assert c.duration <= 61, c.duration
    print(f"[OK] limite de 60s -> {plan.n_chunks} fragmentos de "
          f"~{plan.chunks[0].duration:.0f}s")


def test_silence_cut():
    p = make_tone(TMP / "tone_silence.mp3", 240, with_silence=True)
    sil = audio.detect_silences(p)
    print(f"[OK] silencios detectados: {len(sil)} (primeros: "
          f"{[round(x, 1) for x in sil[:5]]})")
    assert len(sil) > 5, len(sil)
    plan = audio.prepare(p, TMP / "w4", max_bytes=300_000, max_chunk_seconds=600)
    # los cortes deben caer cerca de un silencio
    for c in plan.chunks[1:]:
        near = min((abs(c.start - s) for s in sil), default=99)
        assert near < 6, (c.start, near)
    print(f"[OK] cortes alineados a silencios: "
          f"{[round(c.start, 1) for c in plan.chunks[1:]]}")


def test_srt():
    import groq_tools as gq
    r = gq.TranscriptResult(text="hola", duration=10)
    r.segments = [gq.Segment(0, 2.5, "hola"), gq.Segment(2.5, 3661.75, "mundo")]
    srt = r.to_srt()
    assert "00:00:00,000 --> 00:00:02,500" in srt, srt
    assert "01:01:01,750" in srt, srt
    print("[OK] SRT con horas correcto")
    print(srt)


def test_split_text():
    import groq_tools as gq
    text = "\n\n".join(f"Parrafo {i}. " + "palabra " * 60 for i in range(40))
    blocks = gq._split_text(text, 2000)
    assert all(len(b) <= 2100 for b in blocks), [len(b) for b in blocks]
    assert sum(len(b) for b in blocks) > len(text) * 0.95
    print(f"[OK] texto dividido en {len(blocks)} bloques (max {max(len(b) for b in blocks)} chars)")


if __name__ == "__main__":
    test_duration()
    test_no_split()
    test_split_by_size()
    test_split_by_duration()
    test_silence_cut()
    test_srt()
    test_split_text()
    print("\nTODAS LAS PRUEBAS PASARON")
