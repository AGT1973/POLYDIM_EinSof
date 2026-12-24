"""
Generate narrated MP4 videos (ES & EN) for PPTX5 v4 from rendered slide PNGs and SLIDES_ES / SLIDES_EN specs.
"""
import asyncio
import importlib.util
import subprocess
from pathlib import Path
import edge_tts

BASE = Path(r"E:\SUITE\_______pptx")
TMP = BASE / "_v4_render_tmp"

spec_mod = importlib.util.spec_from_file_location("pptx5_v4", str(BASE / "build_pptx5_v4_story.py"))
mod = importlib.util.module_from_spec(spec_mod)
spec_mod.loader.exec_module(mod)


def build_narration_list(deck_spec: dict, lang: str) -> list[str]:
    scripts = []
    # Slide 1: Cover
    c = deck_spec["cover"]
    if lang == "es":
        s1 = f"{c['title']}. {c['subtitle']}. " + " ".join(f"{k}: {v}." for k, v in c["bullets"])
    else:
        s1 = f"{c['title']}. {c['subtitle']}. " + " ".join(f"{k}: {v}." for k, v in c["bullets"])
    scripts.append(s1)

    # Slide 2: Glossary
    g = deck_spec["glossary"]
    s2 = (
        f"{g['title']}. {g['subtitle']}. "
        + " ".join(f"{k}: {v}." for k, v in g["left_bullets"])
        + " "
        + " ".join(f"{k}: {v}." for k, v in g["right_bullets"])
    )
    scripts.append(s2)

    # Slides 3..27: Pieces
    for p in deck_spec["pieces"]:
        txt = (
            f"{p['title']}. {p['subtitle']}. "
            f"{p['top_title']}: " + " ".join(f"{k}: {v}." for k, v in p["top_bullets"]) + " "
            f"{p['bot_title']}: " + " ".join(f"{k}: {v}." for k, v in p["bot_bullets"]) + " "
            f"{p['flow_text']}."
        )
        scripts.append(txt)

    # Slide 28: Summary
    sm = deck_spec["summary"]
    s28 = (
        f"{sm['title']}. {sm['subtitle']}. "
        f"{sm['left_title']}: " + " ".join(f"{k}: {v}." for k, v in sm["left_bullets"]) + " "
        f"{sm['right_title']}: " + " ".join(f"{k}: {v}." for k, v in sm["right_bullets"])
    )
    scripts.append(s28)
    return scripts


def clean_tts_text(txt: str, is_es: bool) -> str:
    import re
    t = txt.replace("->", " hacia " if is_es else " to ")
    t = t.replace("µs", " microsegundos " if is_es else " microseconds ")
    t = t.replace("<=", " menor o igual a " if is_es else " less than or equal to ")
    t = t.replace(">=", " mayor o igual a " if is_es else " greater than or equal to ")
    t = t.replace("·", ", ").replace("<", " ").replace(">", " ").replace("&", " y " if is_es else " and ")
    t = re.sub(r"\s+", " ", t).strip()
    return t


async def synth_audio(texts: list[str], voices: list[str], out_dir: Path, is_es: bool):
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, txt in enumerate(texts, start=1):
        mp3_p = out_dir / f"slide_{i:02d}.mp3"
        if mp3_p.exists() and mp3_p.stat().st_size > 1000:
            continue
        clean = clean_tts_text(txt, is_es)
        last_err = None
        for v in voices:
            for attempt in range(3):
                try:
                    comm = edge_tts.Communicate(clean, v, rate="+8%")
                    await comm.save(str(mp3_p))
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    await asyncio.sleep(1.5)
            if last_err is None and mp3_p.exists() and mp3_p.stat().st_size > 1000:
                break
        if last_err is not None:
            raise last_err


def render_mp4(lang: str, png_dir: Path, aud_dir: Path, out_mp4: Path):
    seg_dir = TMP / f"segs_{lang}"
    seg_dir.mkdir(parents=True, exist_ok=True)
    concat_file = TMP / f"concat_{lang}.txt"
    lines = []
    for i in range(1, 29):
        png_p = png_dir / f"slide_{i:02d}.png"
        mp3_p = aud_dir / f"slide_{i:02d}.mp3"
        seg_p = seg_dir / f"seg_{i:02d}.mp4"
        if not seg_p.exists() or seg_p.stat().st_size < 1000:
            cmd = [
                "ffmpeg", "-y", "-loop", "1", "-framerate", "2", "-i", str(png_p), "-i", str(mp3_p),
                "-c:v", "libx264", "-tune", "stillimage", "-preset", "ultrafast", "-r", "24",
                "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-shortest", str(seg_p)
            ]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f"ffmpeg seg {i} failed: {r.stderr[-400:]}")
        lines.append(f"file '{seg_p.as_posix()}'")
    concat_file.write_text("\n".join(lines), encoding="utf-8")
    r = subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", "-movflags", "+faststart", str(out_mp4)],
        capture_output=True, text=True
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg concat failed: {r.stderr[-400:]}")
    print(f"MP4 SAVED: {out_mp4} ({out_mp4.stat().st_size} B)")


async def main():
    es_texts = build_narration_list(mod.SLIDES_ES, "es")
    en_texts = build_narration_list(mod.SLIDES_EN, "en")
    await synth_audio(es_texts, ["es-AR-TomasNeural", "es-ES-AlvaroNeural"], TMP / "aud_es", True)
    await synth_audio(en_texts, ["en-US-AndrewNeural", "en-US-GuyNeural", "en-US-AriaNeural"], TMP / "aud_en", False)
    render_mp4("es", TMP / "es", TMP / "aud_es", BASE / "POLYDIM_PPTX5_ARQUITECTURA_SUITE_ES_v4_2026_12.mp4")
    render_mp4("en", TMP / "en", TMP / "aud_en", BASE / "POLYDIM_PPTX5_SUITE_ARCHITECTURE_EN_v4_2026_12.mp4")


if __name__ == "__main__":
    asyncio.run(main())
