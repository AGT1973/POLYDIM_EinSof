#!/usr/bin/env python3
"""
Builds Video 3 (MVMs: Micro Vector Models) production media in ES & EN:
- Custom 1280x720 JPEG thumbnails (zero text/logo overlap)
- 1920x1080 PIL slide frames mirroring build_video3_mvm_pptx.py
- Neural narration via edge-tts + 20fps H.264/AAC MP4 via ffmpeg
- video3_media_manifest.json + Portada_MVMS_ES_EN_03.md
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import subprocess
import sys
from typing import Any

import edge_tts
from PIL import Image, ImageDraw, ImageFont

ROOT_LAB = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_LAB))
import build_video3_mvm_pptx as deck  # noqa: E402

FONT_REG_PATH = r"C:\Windows\Fonts\segoeui.ttf"
FONT_BOLD_PATH = r"C:\Windows\Fonts\segoeuib.ttf"
AVATAR_PATH = ROOT_LAB.parent / "_______pptx" / "polydim_avatar.png"

THUMB_ES = deck.OUT_PPTX_DIR / "miniaturas" / "thumb_mvms_es_principal.jpg"
THUMB_EN = deck.OUT_PPTX_DIR / "miniaturas" / "thumb_mvms_en_principal.jpg"
MP4_ES = deck.OUT_PPTX_DIR / "POLYDIM_VIDEO3_MVMS_ES_2026_12.mp4"
MP4_EN = deck.OUT_PPTX_DIR / "POLYDIM_VIDEO3_MVMS_EN_2026_12.mp4"
MANIFEST_PATH = ROOT_LAB / "video3_media_manifest.json"
PORTADA_MD = deck.OUT_PPTX_DIR / "Portada_MVMS_ES_EN_03.md"

PX_PER_IN = 144  # 13.333 * 144 = 1920, 7.500 * 144 = 1080


def px(inches: float) -> int:
    return round(inches * PX_PER_IN)


def hex_tuple(hx: str) -> tuple[int, int, int]:
    hx = hx.lstrip("#")
    return int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)


def load_font(bold: bool, pt_size: float) -> ImageFont.FreeTypeFont:
    # 1 pt at 144 DPI = 2.0 px
    px_size = max(12, round(pt_size * (PX_PER_IN / 72.0)))
    return ImageFont.truetype(FONT_BOLD_PATH if bold else FONT_REG_PATH, px_size)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textlength(cand, font=font) <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def draw_rounded_box(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    fill_hex: str,
    outline_hex: str | None = None,
    radius: int = 16,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(
        [x, y, x + w, y + h],
        radius=radius,
        fill=hex_tuple(fill_hex),
        outline=hex_tuple(outline_hex) if outline_hex else None,
        width=width if outline_hex else 0,
    )


def build_thumbnail(lang: str, data: dict[str, Any], out_path: pathlib.Path) -> None:
    es = lang == "es"
    b1 = data["bench_1_communication"]
    b2 = data["bench_2_10_mvms_cpu_footprint"]
    b3 = data["bench_3_redteam_resilience"]
    vs = data["comparison_summary"]["vs_models"]
    sp_min = vs[0]["speedup_vs_wall_x"]
    sp_max = vs[1]["speedup_vs_wall_x"]

    W, H = 1280, 720
    img = Image.new("RGB", (W, H), (11, 18, 32))
    draw = ImageDraw.Draw(img)

    f_pill = ImageFont.truetype(FONT_BOLD_PATH, 26)
    f_big1 = ImageFont.truetype(FONT_BOLD_PATH, 62)
    f_big2 = ImageFont.truetype(FONT_BOLD_PATH, 58)
    f_box = ImageFont.truetype(FONT_BOLD_PATH, 29)
    f_foot = ImageFont.truetype(FONT_BOLD_PATH, 24)

    # Top pill (strictly left side <= 810px)
    pill_txt = "PARTE 3 · MVMs (HORMIGAS VECTORIALES)" if es else "PART 3 · MVMs (MICRO VECTOR MODELS)"
    pw = int(draw.textlength(pill_txt, font=f_pill)) + 52
    draw.rounded_rectangle([58, 44, 58 + pw, 102], radius=22, fill=(5, 150, 105))
    draw.text((84, 58), pill_txt, font=f_pill, fill=(255, 255, 255))

    # Headline lines strictly confined to x <= 800 so logo at x=845..1225 never touches text
    line1 = f"10 MVMs EN {b2['peak_traced_ram_mb']:.3f} MB" if es else f"10 MVMs IN {b2['peak_traced_ram_mb']:.3f} MB"
    line2 = f"{sp_min:.1f}×–{sp_max:.1f}× MÁS RÁPIDO" if es else f"{sp_min:.1f}×–{sp_max:.1f}× FASTER"
    draw.text((58, 156), line1, font=f_big1, fill=(255, 255, 255))
    draw.text((58, 246), line2, font=f_big2, fill=(245, 158, 11))

    # Highlight box strictly <= 805px wide
    box_txt = (
        f"{b1['pmtp_shm_mvm']['inter_mvm_tokens']} TOKENS INTERNOS · {b3['fail_closed_rate']} FAIL-CLOSED"
        if es
        else f"{b1['pmtp_shm_mvm']['inter_mvm_tokens']} INTERNAL TOKENS · {b3['fail_closed_rate']} FAIL-CLOSED"
    )
    bw = min(755, int(draw.textlength(box_txt, font=f_box)) + 52)
    draw.rounded_rectangle([58, 376, 58 + bw, 464], radius=22, fill=(15, 23, 42), outline=(16, 185, 129), width=3)
    draw.text((84, 403), box_txt, font=f_box, fill=(110, 231, 183))

    # Sub-metrics line
    sub_txt = (
        f"{b2['total_suite_ms']:.1f} ms en CPU vs. Qwen3 & Mathesis-Quantum"
        if es
        else f"{b2['total_suite_ms']:.1f} ms on CPU vs. Qwen3 & Mathesis-Quantum"
    )
    draw.text((58, 514), sub_txt, font=f_pill, fill=(203, 213, 225))

    # Footer
    foot_txt = (
        "POLYDIM + Mathesis · Nivel Inicial + Técnico (Parte 3)"
        if es
        else "POLYDIM + Mathesis · Initial + Technical Level (Part 3)"
    )
    draw.text((58, 636), foot_txt, font=f_foot, fill=(148, 163, 184))

    # Avatar right column: x=855..1235 (380x380), vertically centered around y=165..545
    if AVATAR_PATH.exists():
        av = Image.open(AVATAR_PATH).convert("RGBA").resize((380, 380), Image.Resampling.LANCZOS)
        img.paste(av, (855, 165), av)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=92, optimize=True)


def render_slides_1080p(lang: str, data: dict[str, Any], assets_dir: pathlib.Path) -> list[pathlib.Path]:
    slides_spec = deck.build_slides_spec(lang, data)
    total = len(slides_spec)
    slides_dir = assets_dir / "slides_1080p"
    slides_dir.mkdir(parents=True, exist_ok=True)

    footer_text = (
        "POLYDIM · Parte 3: MVMs (Micro Vector Models) — Ariel García Traba (Independent Research) · github.com/AGT1973/POLYDIM_EinSof"
        if lang == "es"
        else "POLYDIM · Part 3: MVMs (Micro Vector Models) — Ariel García Traba (Independent Research) · github.com/AGT1973/POLYDIM_EinSof"
    )

    f_tag = load_font(True, 10.5)
    f_title = load_font(True, 20.5)
    f_sub = load_font(False, 12.0)
    f_ch = load_font(True, 12.0)
    f_bul = load_font(False, 11.0)
    f_bul_b = load_font(True, 11.5)
    f_co = load_font(True, 10.5)
    f_ft = load_font(False, 9.0)

    out_paths: list[pathlib.Path] = []
    for idx, spec in enumerate(slides_spec, start=1):
        blk = deck.BLOCKS[spec["block"]]
        im = Image.new("RGB", (1920, 1080), hex_tuple(deck.BG_SLIDE))
        draw = ImageDraw.Draw(im)

        # Top left pill
        draw_rounded_box(draw, px(0.55), px(0.32), px(5.40), px(0.36), blk["fill"], blk["accent"], radius=12, width=2)
        draw.text((px(0.68), px(0.37)), spec["tag"], font=f_tag, fill=hex_tuple(blk["accent"]))

        # Counter pill
        draw_rounded_box(draw, px(11.75), px(0.32), px(1.03), px(0.36), deck.CARD_BG, deck.BORDER, radius=12, width=2)
        cnt_txt = f"{idx:02d} / {total:02d}"
        cw = draw.textlength(cnt_txt, font=f_tag)
        draw.text((px(11.75) + (px(1.03) - cw) / 2, px(0.37)), cnt_txt, font=f_tag, fill=hex_tuple(deck.TEXT_MUTED))

        # Title & subtitle
        title_lines = wrap_text(draw, spec["title"], f_title, px(12.23))
        draw.text((px(0.55), px(0.74)), title_lines[0], font=f_title, fill=hex_tuple(deck.TEXT_DARK))
        sub_lines = wrap_text(draw, spec["subtitle"], f_sub, px(12.23))
        draw.text((px(0.55), px(1.26)), " ".join(sub_lines[:2]) if len(sub_lines) == 1 else sub_lines[0],
                  font=f_sub, fill=hex_tuple(deck.TEXT_MUTED))

        # Left card
        draw_rounded_box(draw, px(0.55), px(1.82), px(4.25), px(5.10), deck.CARD_BG, deck.BORDER, radius=22, width=2)
        draw_rounded_box(draw, px(0.75), px(2.00), px(3.85), px(0.48), blk["fill"], blk["accent"], radius=14, width=2)
        draw.text((px(0.88), px(2.11)), spec["card_head"], font=f_ch, fill=hex_tuple(blk["accent"]))

        # Bullets with pixel wrapping
        y_cur = px(2.68)
        max_bw = px(3.60)
        for btxt in spec["bullets"]:
            lines = wrap_text(draw, btxt, f_bul, max_bw)
            draw.text((px(0.75), y_cur), "\u2022", font=f_bul_b, fill=hex_tuple(blk["accent"]))
            for li, ln in enumerate(lines):
                draw.text((px(0.95), y_cur + li * 30), ln, font=f_bul, fill=hex_tuple(deck.TEXT_BODY))
            y_cur += len(lines) * 30 + 22

        # Callout box
        draw_rounded_box(draw, px(0.75), px(5.95), px(3.85), px(0.78), deck.CALLOUT_BG, deck.BORDER, radius=14, width=2)
        co_lines = wrap_text(draw, spec["callout"], f_co, px(3.55))
        total_co_h = len(co_lines) * 26
        co_y0 = px(5.95) + max(8, (px(0.78) - total_co_h) // 2)
        for ci, cln in enumerate(co_lines[:3]):
            draw.text((px(0.90), co_y0 + ci * 26), cln, font=f_co, fill=hex_tuple(deck.TEXT_DARK))

        # Right card + chart
        draw_rounded_box(draw, px(5.00), px(1.82), px(7.78), px(5.10), deck.CARD_BG, deck.BORDER, radius=22, width=2)
        chart_img = Image.open(assets_dir / f"chart_{idx:02d}.png").convert("RGB")
        chart_resized = chart_img.resize((px(7.54), px(4.56)), Image.Resampling.LANCZOS)
        im.paste(chart_resized, (px(5.12), px(2.04)))

        # Footer
        draw.text((px(0.55), px(7.08)), footer_text, font=f_ft, fill=hex_tuple(deck.TEXT_FOOTER))

        out_slide = slides_dir / f"slide_{idx:02d}.png"
        im.save(out_slide, format="PNG")
        out_paths.append(out_slide)
    return out_paths


def build_narrations(lang: str, data: dict[str, Any]) -> list[str]:
    b1 = data["bench_1_communication"]
    b2 = data["bench_2_10_mvms_cpu_footprint"]
    b3 = data["bench_3_redteam_resilience"]
    b4 = data["bench_4_ollama_aladin_baseline"]
    vs = data["comparison_summary"]["vs_models"]
    m_qwen = b4["models"][0]
    m_math = b4["models"][1]
    v_qwen = vs[0]
    v_math = vs[1]

    if lang == "es":
        return [
            f"Bienvenidos a la Parte 3 de POLYDIM: MVMs o Micro Vector Models en silicio real. Hoy mostramos cómo diez mini agentes geométricos ejecutan tareas cotidianas con cero tokens internos, apenas {b2['peak_traced_ram_mb']:.3f} megabytes de RAM pico, y entre {v_qwen['speedup_vs_wall_x']:.1f} y {v_math['speedup_vs_wall_x']:.1f} veces más rápido que modelos locales autorregresivos en CPU.",
            f"Empecemos sin matemática. Cuando tres agentes de inteligencia artificial se hablan encadenando texto JSON en fila india, cada ronda mueve {b1['json_1d_3hop']['avg_bytes_per_round']} bytes, unos {b1['json_1d_3hop']['est_tokens_per_round']} tokens estimados. Es como mandar un camión de mudanzas por una nota de dos palabras. Con memoria compartida, las hormigas digitales intercambian cero tokens.",
            f"¿Cómo funciona una MVM? En la puerta humana acepta texto o JSON normal. Adentro, MathesisDuckVM valida los datos en {b1['mathesis_duck_vm_ram']['p50_ms']:.3f} milisegundos de mediana y opera sobre la memoria Stiefel con error de diez a la menos dieciséis, entregando una decisión auditada.",
            f"No hablamos de conceptos abstractos: probamos diez MVMs reales definidas en everyday_mvms punto py. Desde triaje de correos, agenda y auditoría de facturas, hasta guardias anti-fugas, indexador vectorial y oráculo matemático. Las diez pasaron admisibilidad en CPU con un promedio de {b2['mean_mvm_ms']:.2f} milisegundos cada una.",
            "A nivel técnico, la arquitectura separa dos carriles sobre la variedad de Stiefel cuatro por sesenta y cuatro: MathesisDuckVM con suma compensada en RAM, y PmtpShmBus para transferir slabs binarios FP64 emitiendo solo su identificador. Tres compuertas bloquean errores de finitud, ortogonalidad y gauge.",
            f"En el Benchmark 1 de cincuenta rondas, MathesisDuckVM en RAM marcó {b1['mathesis_duck_vm_ram']['p50_ms']:.3f} milisegundos de mediana frente a {b1['json_1d_3hop']['p50_ms']:.3f} del circuito JSON en tres saltos. También reportamos con honestidad que PMTP en memoria compartida entre procesos tarda {b1['pmtp_shm_mvm']['p50_ms']:.2f} milisegundos por el costo de crear segmentos en Windows.",
            f"La diferencia clave aparece en los tokens y la estabilidad. Mientras el circuito JSON de tres saltos quema {b1['json_1d_3hop']['est_tokens_per_round']} tokens estimados por vuelta, PMTP y DuckVM registran cero tokens internos y sostienen un defecto Stiefel máximo de cuatro coma cuatro cuatro por diez a la menos dieciséis.",
            f"En el Benchmark 2 medimos con tracemalloc toda la suite de diez MVMs en CPU local sin GPU. El tiempo total fue de {b2['total_suite_ms']:.1f} milisegundos, con un pico de {b2['peak_traced_ram_mb']:.3f} megabytes y cero coma cero cuarenta y dos megabytes en estado estable. Cabe holgadamente en la caché de cualquier notebook.",
            f"En el Benchmark 4 comparamos las mismas diez tareas contra Ollama corriendo en CPU sobre nuestro nodo ALADIN, excluyendo el warmup. Las diez MVMs completaron en {b2['total_suite_ms']:.1f} milisegundos frente a {m_qwen['wall_total_ms']:.0f} milisegundos de Qwen 3 uno punto siete B y {m_math['wall_total_ms']:.0f} de Mathesis Quantum uno punto cinco B: entre treinta y nueve coma ocho y cuarenta y dos coma dos veces más rápido.",
            f"Si miramos los tokens reales medidos en ALADIN con límite de treinta y dos tokens de salida y modo thinking desactivado, Qwen 3 consumió {m_qwen['total_tokens']} tokens y Mathesis Quantum {m_math['total_tokens']}. Las diez MVMs consumieron exactamente cero tokens internos.",
            f"En memoria la brecha supera cuatro mil veces. Las diez MVMs usaron {b2['peak_traced_ram_mb']:.3f} megabytes trazados frente a {m_qwen['model_size_mb']:.0f} megabytes de Qwen 3 y {m_math['model_size_mb']:.0f} megabytes de Mathesis Quantum. Esto permite correr cientos de especialistas en paralelo en una sola máquina.",
            "Con transparencia radical: las MVMs no reemplazan a un LLM cuando necesitás redactar prosa abierta, resumir literatura o conversar con personas. Lo que hacen es ruteo vectorial determinista y guardrails sin quemar cómputo autorregresivo en tareas mecánicas.",
            f"El Benchmark 3 puso a prueba la seguridad con ocho ataques adversarios: tres intentos de inyectar texto o JSON en memoria compartida y cinco entradas hostiles al DuckVM incluyendo booleanos, nulos, NaN, infinito y enteros mayores a dos a la cincuenta y tres. El cien por ciento fue rechazado en modo fail-closed.",
            "En la práctica esto cambia tres escalas. Los estudiantes experimentan sistemas multi-agente en su laptop a costo cero; las PyMEs automatizan correos, facturas y agenda sin pagar tokens internos; y los datacenters descargan tareas deterministas a CPU para liberar sus GPUs.",
            "No tenés que creerlo por fe: podés auditarlo y correr bench_video3_mvm punto py en un solo comando y verificar cada dígito en el JSON de salida.",
            "Toda la serie, con los videos uno, dos y tres en español e inglés, más el código abierto y el paper en Zenodo, está disponible en nuestro repositorio oficial de GitHub y en el canal EinSof Polydim. Muchas gracias."
        ]

    return [
        f"Welcome to POLYDIM Part 3: Micro Vector Models on real silicon. Today we show how ten geometric micro-agents handle routine tasks with zero internal tokens, just {b2['peak_traced_ram_mb']:.3f} megabytes of peak RAM, and {v_qwen['speedup_vs_wall_x']:.1f} to {v_math['speedup_vs_wall_x']:.1f} times faster than local autoregressive baselines on CPU.",
        f"Let us start without math. When three AI agents pass 1D JSON text back and forth, each round pushes {b1['json_1d_3hop']['avg_bytes_per_round']} bytes, roughly {b1['json_1d_3hop']['est_tokens_per_round']} estimated tokens. That is like sending a moving truck for a two-word sticky note. Over shared memory, digital ants exchange zero internal tokens.",
        f"How does one MVM work? At the human gate it takes normal JSON or text. Inside, MathesisDuckVM validates state in {b1['mathesis_duck_vm_ram']['p50_ms']:.3f} milliseconds median and preserves Stiefel accuracy at machine epsilon, returning a verified decision.",
        f"These are not toy concepts: we benchmarked ten real MVMs from everyday_mvms dot py, covering email triage, scheduling, invoice auditing, anti-leak DLP, vector indexing, and math verification. All ten passed admissibility on local CPU averaging {b2['mean_mvm_ms']:.2f} milliseconds each.",
        "On the technical side, two lanes cooperate on the Stiefel manifold St 4 64: MathesisDuckVM using compensated summation in RAM, and PmtpShmBus transferring binary FP64 slabs while emitting only a slab identifier. Three gates enforce finiteness, orthogonality, and gauge consistency.",
        f"In Benchmark 1 over fifty rounds, MathesisDuckVM in RAM achieved {b1['mathesis_duck_vm_ram']['p50_ms']:.3f} milliseconds median compared to {b1['json_1d_3hop']['p50_ms']:.3f} for 3-hop 1D JSON. We also openly report that cross-process PMTP shared memory took {b1['pmtp_shm_mvm']['p50_ms']:.2f} milliseconds due to Windows shared-memory allocation overhead.",
        f"The real divergence appears in tokens and numerical stability. While 3-hop 1D JSON burns about {b1['json_1d_3hop']['est_tokens_per_round']} estimated tokens per round, PMTP and DuckVM use zero internal tokens and maintain a maximum Stiefel defect of 4.44 times 10 to the minus 16.",
        f"In Benchmark 2 we profiled all ten MVMs on local CPU with tracemalloc and zero GPU. Total execution took {b2['total_suite_ms']:.1f} milliseconds, peaking at {b2['peak_traced_ram_mb']:.3f} megabytes and settling at {b2['current_traced_ram_mb']:.3f} megabytes. It fits comfortably inside a laptop cache.",
        f"In Benchmark 4 we ran the same ten tasks against CPU Ollama on our ALADIN node after warmup. The ten MVMs finished in {b2['total_suite_ms']:.1f} milliseconds versus {m_qwen['wall_total_ms']:.0f} milliseconds for Qwen3 1.7B and {m_math['wall_total_ms']:.0f} for Mathesis Quantum 1.5B, a 39.8x to 42.2x speedup.",
        f"Looking at actual token counts measured on ALADIN with 32 max eval tokens and thinking disabled, Qwen3 consumed {m_qwen['total_tokens']} tokens and Mathesis Quantum used {m_math['total_tokens']} tokens. The ten MVMs consumed zero internal tokens.",
        f"In memory footprint the gap exceeds four thousand times: {b2['peak_traced_ram_mb']:.3f} megabytes traced for ten MVMs versus {m_qwen['model_size_mb']:.0f} megabytes for Qwen3 and {m_math['model_size_mb']:.0f} megabytes for Mathesis Quantum, enabling hundreds of concurrent specialists on one host.",
        "With radical honesty: MVMs do not replace LLMs for open-ended prose, creative writing, or human dialogue. MVMs perform deterministic vector routing and guardrails so you stop wasting autoregressive compute on mechanical checks.",
        f"Benchmark 3 tested security with eight adversarial probes: three attempts to inject 1D payloads into shared memory and five hostile DuckVM inputs including booleans, None, NaN, infinity, and 2 to the 54. All eight were blocked 100 percent fail-closed.",
        "In practice this unlocks three scales: students experiment with multi-agent systems on any laptop for zero dollars; SMEs automate triage and audits without internal token bills; and datacenters offload routine routing from expensive GPUs back to CPU RAM.",
        "Do not take it on faith: you can audit and run bench_video3_mvm dot py in one command and verify every single number in the output JSON.",
        "The complete series, with Videos 1, 2, and 3 in Spanish and English, open source code, and the Zenodo paper, is linked on our GitHub repository and the EinSof Polydim YouTube channel. Thank you for watching."
    ]


async def synth_all_tts(narrations: list[str], voice: str, rate: str, audio_dir: pathlib.Path) -> list[pathlib.Path]:
    audio_dir.mkdir(parents=True, exist_ok=True)
    paths: list[pathlib.Path] = []
    fallback_voice = "es-ES-AlvaroNeural" if voice.startswith("es-") else "en-US-GuyNeural"
    for idx, text in enumerate(narrations, start=1):
        out_mp3 = audio_dir / f"narration_{idx:02d}.mp3"
        if out_mp3.exists() and out_mp3.stat().st_size > 1000:
            paths.append(out_mp3)
            continue
        last_err: Exception | None = None
        for attempt in range(1, 5):
            use_voice = voice if attempt <= 3 else fallback_voice
            try:
                comm = edge_tts.Communicate(text, voice=use_voice, rate=rate)
                await comm.save(str(out_mp3))
                if out_mp3.exists() and out_mp3.stat().st_size > 1000:
                    break
                raise RuntimeError("Empty MP3 produced")
            except Exception as exc:
                last_err = exc
                if out_mp3.exists():
                    out_mp3.unlink()
                await asyncio.sleep(1.5 * attempt)
        else:
            raise RuntimeError(f"TTS failed on slide {idx}: {last_err}")
        paths.append(out_mp3)
    return paths


def probe_duration(path: pathlib.Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        text=True,
    )
    return float(out.strip())


def format_mmss(sec: float) -> str:
    tot = int(round(sec))
    return f"{tot // 60:02d}:{tot % 60:02d}"


def build_video_for_lang(lang: str, data: dict[str, Any], assets_dir: pathlib.Path, out_mp4: pathlib.Path) -> dict[str, Any]:
    slide_pngs = render_slides_1080p(lang, data, assets_dir)
    narrations = build_narrations(lang, data)
    voice = "es-AR-TomasNeural" if lang == "es" else "en-US-AndrewNeural"
    rate = "+5%" if lang == "es" else "+4%"
    audio_dir = assets_dir / "audio_tts"
    seg_dir = assets_dir / "video_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    mp3s = asyncio.run(synth_all_tts(narrations, voice, rate, audio_dir))

    concat_list = seg_dir / "concat_list.txt"
    lines_concat: list[str] = []
    timings: list[dict[str, Any]] = []
    cur_t = 0.0

    for idx, (spng, mp3) in enumerate(zip(slide_pngs, mp3s), start=1):
        raw_dur = probe_duration(mp3)
        pad = 1.4 if idx == len(slide_pngs) else 0.55
        seg_mp4 = seg_dir / f"seg_{idx:02d}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-loop", "1", "-framerate", "20", "-i", str(spng),
                "-i", str(mp3),
                "-vf", "scale=1920:1080,format=yuv420p",
                "-af", f"apad=pad_dur={pad:.2f}",
                "-t", f"{raw_dur + pad:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "20", "-r", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k",
                str(seg_mp4),
            ],
            stdin=subprocess.DEVNULL,
            check=True,
        )
        real_seg_dur = probe_duration(seg_mp4)
        timings.append({
            "slide": idx,
            "start_sec": round(cur_t, 2),
            "start_mmss": format_mmss(cur_t),
            "duration_sec": round(real_seg_dur, 2),
        })
        cur_t += real_seg_dur
        safe_p = str(seg_mp4).replace("\\", "/")
        lines_concat.append(f"file '{safe_p}'")

    concat_list.write_text("\n".join(lines_concat) + "\n", encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy", "-movflags", "+faststart",
            str(out_mp4),
        ],
        stdin=subprocess.DEVNULL,
        check=True,
    )
    final_dur = probe_duration(out_mp4)
    return {
        "mp4": str(out_mp4),
        "bytes": out_mp4.stat().st_size,
        "duration_sec": round(final_dur, 2),
        "duration_mmss": format_mmss(final_dur),
        "slides_count": len(slide_pngs),
        "voice": voice,
        "timings": timings,
    }


def write_portada_md(manifest: dict[str, Any], data: dict[str, Any]) -> None:
    b1 = data["bench_1_communication"]
    b2 = data["bench_2_10_mvms_cpu_footprint"]
    b3 = data["bench_3_redteam_resilience"]
    b4 = data["bench_4_ollama_aladin_baseline"]
    vs = data["comparison_summary"]["vs_models"]
    m_qwen = b4["models"][0]
    m_math = b4["models"][1]
    v_qwen = vs[0]
    v_math = vs[1]

    es_t = manifest["es"]["timings"]
    en_t = manifest["en"]["timings"]

    md = f"""# Portada Introductoria para LinkedIn y YouTube — POLYDIM Parte 3 · MVMs (ES & EN)


## VERSIÓN CASTELLANO (Video: `POLYDIM_VIDEO3_MVMS_ES_2026_12.mp4` · {manifest['es']['duration_mmss']} · 16 láminas)

10 "Hormigas Digitales" (MVMs) en {b2['peak_traced_ram_mb']:.3f} MB de RAM: {v_qwen['speedup_vs_wall_x']:.1f}×–{v_math['speedup_vs_wall_x']:.1f}× más rápidas y 0 tokens internos | POLYDIM Parte 3

**Carilla introductoria (copiar y pegar en LinkedIn / YouTube):**

### Nivel Alto (Ejecutivo / Divulgación)
¿Para qué levantar un LLM de ~1,500 MB cuando solo necesitás clasificar un correo, revisar una factura o verificar una regla? En esta **Parte 3 (16 láminas respaldadas por mediciones reales en silicio)** mostramos qué cambia al reemplazar cadenas de texto JSON 1D por **10 MVMs (Micro Vector Models)**: especialistas livianas que coordinan sin hablarse en texto y reservan al LLM grande únicamente para redactar la respuesta final al humano.

### Nivel Bajo (Ingeniería / Silicio)
- **Cero tokens internos:** En 50 rondas (`D=64, k=4`), el circuito JSON en 3 saltos mueve `{b1['json_1d_3hop']['avg_bytes_per_round']:,} B` (`~{b1['json_1d_3hop']['est_tokens_per_round']:,}` tokens estimados/ronda). Con `PmtpShmBus` y `MathesisDuckVM`, los mismos agentes intercambian **`0` tokens internos** con defecto Stiefel máximo `{b1['mathesis_duck_vm_ram']['max_stiefel_defect']:.3e}`.
- **Huella diminuta en CPU local:** Las **10 MVMs** completas (`EmailTriageMVM` a `SovereignRouterMVM`) corren en **`{b2['total_suite_ms']:.1f} ms`**, con pico de **`{b2['peak_traced_ram_mb']:.3f} MB`** de RAM trazada (`{v_qwen['footprint_ratio_x']:,.1f}×`–`{v_math['footprint_ratio_x']:,.1f}×` menor memoria que modelos locales compactos).
- **Línea base Ollama CPU (ALADIN) y nota metodológica honesta:** Sobre las mismas 10 tareas (`temp=0.0, num_predict=32, num_ctx=512, think=False` en Qwen3, post-warmup), `10 MVMs` en **CPU local** (`{b2['total_suite_ms']:.1f} ms`, `0` tok) fueron **`{v_qwen['speedup_vs_wall_x']:.2f}×` más rápidas** (`{v_qwen['speedup_vs_server_x']:.2f}×` vs. `server_total_ms`) que `{m_qwen['model']}` (`wall={m_qwen['wall_total_ms']:.2f} ms`, `server={m_qwen['server_total_ms']:.2f} ms`, `{m_qwen['total_tokens']}` tok) y **`{v_math['speedup_vs_wall_x']:.2f}×` más rápidas** (`{v_math['speedup_vs_server_x']:.2f}×` vs. `server_total_ms`) que `{m_math['model']}` (`wall={m_math['wall_total_ms']:.2f} ms`, `server={m_math['server_total_ms']:.2f} ms`, `{m_math['total_tokens']:,}` tok) en **nodo CPU ALADIN vía LAN**. Aclaración clave: se comparan clases de cómputo y nodos distintos (ruteo determinista $St(4,64)$ en CPU local vs. decodificación autorregresiva 1.5B–1.7B en CPU remota); las MVMs reemplazan el ruteo estructurado, no la redacción abierta de un LLM.
- **Seguridad Fail-Closed ({b3['fail_closed_rate']}):** `{b3['shm_1d_rejected']}/{b3['shm_1d_attacks']}` inyecciones 1D a SHM + `{b3['duck_frontier_rejected']}/{b3['duck_frontier_attacks']}` entradas hostiles (`bool`, `None`, `NaN`, `Inf`, `2^54`) bloqueadas.

⏱️ **Capítulos del video ({manifest['es']['duration_mmss']}):**

- `{es_t[0]['start_mmss']}` Bloque 1 · Portada y analogía: camión de texto 1D vs. hormigas digitales
- `{es_t[3]['start_mmss']}` Bloque 2 · Las 10 MVMs reales (`everyday_mvms.py`) y arquitectura Stiefel
- `{es_t[5]['start_mmss']}` Bloque 3 · Benchmarks 1 y 2: latencia, tokens internos y `{b2['peak_traced_ram_mb']:.3f} MB` en CPU
- `{es_t[8]['start_mmss']}` Bloque 4 · Benchmark 4 vs. Ollama CPU (`{m_qwen['model']}` y `{m_math['model']}`) + alcance honesto
- `{es_t[12]['start_mmss']}` Bloque 5 · Red-Team `{b3['fail_closed_rate']}` fail-closed, impacto, reproducibilidad y serie completa

🔗 **Enlaces directos (código abierto, video 1 & 2 y material completo):**

- **GitHub (Repositorio oficial):** https://github.com/AGT1973/POLYDIM_EinSof
- **Zenodo DOI:** https://doi.org/10.5281/zenodo.21209973
- **Google Drive (Carpeta pública POLYDIM):** https://drive.google.com/drive/folders/1UwZz8s7isU4S30kQe1Ct8LtuKQFPmvMZ
- **YouTube Serie ES:** [Video 1](https://youtu.be/Occki2mjnUw) | [Video 2](https://youtu.be/QTAtBCAk28k) | **Video 3 (este video):** https://youtu.be/9BeO5oIr8mc | [Playlist ES](https://www.youtube.com/playlist?list=PLIeHeZFkwdKg)

Autor: **Ariel García Traba** — *Independent Research / POLYDIM-EinsofOS Research Initiative*.

#POLYDIM #PMTP #Mathesis #MVM #InteligenciaArtificial #AhorroDeTokens #AgentesIA #OpenSource


## 🇬🇧 ENGLISH VERSION (Video: `POLYDIM_VIDEO3_MVMS_EN_2026_12.mp4` · {manifest['en']['duration_mmss']} · 16 slides)

10 "Digital Ants" (MVMs) in {b2['peak_traced_ram_mb']:.3f} MB RAM: {v_qwen['speedup_vs_wall_x']:.1f}×–{v_math['speedup_vs_wall_x']:.1f}× Faster & 0 Internal Tokens | POLYDIM Part 3

**LinkedIn / YouTube Intro Post (copy & paste):**

### High-Level (Executive / Plain-Language)
Why spin up a ~1.5 GB autoregressive LLM just to classify an email, check an invoice, or enforce a deterministic rule? In **Part 3 (16 slides backed by real silicon benchmarks)** we show what changes when 1D JSON chains are replaced by **10 MVMs (Micro Vector Models)**: tiny specialists that coordinate without text tokens and leave the large LLM strictly for open-ended prose toward humans.

### Low-Level (Engineering / Silicon)
- **Zero internal tokens:** Across 50 rounds (`D=64, k=4`), 3-hop 1D JSON ships `{b1['json_1d_3hop']['avg_bytes_per_round']:,} B` (`~{b1['json_1d_3hop']['est_tokens_per_round']:,}` est. tokens/round). With `PmtpShmBus` and `MathesisDuckVM`, the same agents exchange **`0` internal tokens** at `{b1['mathesis_duck_vm_ram']['max_stiefel_defect']:.3e}` max Stiefel defect.
- **Tiny CPU footprint:** All **10 MVMs** (`EmailTriageMVM` to `SovereignRouterMVM`) run in **`{b2['total_suite_ms']:.1f} ms`**, peaking at **`{b2['peak_traced_ram_mb']:.3f} MB`** traced RAM (`{v_qwen['footprint_ratio_x']:,.1f}×`–`{v_math['footprint_ratio_x']:,.1f}×` smaller than compact local LLMs).
- **ALADIN CPU Ollama baseline & honest methodological scope:** On the same 10 tasks (`temp=0.0, num_predict=32, num_ctx=512, Qwen3 think=False`, post-warmup), `10 MVMs` on **local CPU** (`{b2['total_suite_ms']:.1f} ms`, `0` tok) ran **`{v_qwen['speedup_vs_wall_x']:.2f}×` faster** (`{v_qwen['speedup_vs_server_x']:.2f}×` vs. `server_total_ms`) than `{m_qwen['model']}` (`wall={m_qwen['wall_total_ms']:.2f} ms`, `server={m_qwen['server_total_ms']:.2f} ms`, `{m_qwen['total_tokens']}` tok) and **`{v_math['speedup_vs_wall_x']:.2f}×` faster** (`{v_math['speedup_vs_server_x']:.2f}×` vs. `server_total_ms`) than `{m_math['model']}` (`wall={m_math['wall_total_ms']:.2f} ms`, `server={m_math['server_total_ms']:.2f} ms`, `{m_math['total_tokens']:,}` tok) on **ALADIN LAN CPU**. Explicit caveat: this compares distinct hardware nodes and compute classes (deterministic $St(4,64)$ routing on local CPU vs. 1.5B–1.7B autoregressive decoding on remote LAN CPU); MVMs replace structured routing, not open-ended LLM writing.
- **Fail-Closed Guard ({b3['fail_closed_rate']}):** `{b3['shm_1d_rejected']}/{b3['shm_1d_attacks']}` 1D SHM injections + `{b3['duck_frontier_rejected']}/{b3['duck_frontier_attacks']}` hostile inputs (`bool`, `None`, `NaN`, `Inf`, `2^54`) rejected.

⏱️ **Video Chapters ({manifest['en']['duration_mmss']}):**

- `{en_t[0]['start_mmss']}` Block 1 · Cover & analogy: 1D text truck vs. digital ants
- `{en_t[3]['start_mmss']}` Block 2 · The 10 real MVMs (`everyday_mvms.py`) & Stiefel architecture
- `{en_t[5]['start_mmss']}` Block 3 · Benchmarks 1 & 2: latency, internal tokens & `{b2['peak_traced_ram_mb']:.3f} MB` on CPU
- `{en_t[8]['start_mmss']}` Block 4 · Benchmark 4 vs. CPU Ollama (`{m_qwen['model']}` & `{m_math['model']}`) + honest scope
- `{en_t[12]['start_mmss']}` Block 5 · Red-Team `{b3['fail_closed_rate']}` fail-closed, impact, reproducibility & full series

🔗 **Direct Links (open-source code, Videos 1 & 2 & full folder):**

- **GitHub (Official Repository):** https://github.com/AGT1973/POLYDIM_EinSof
- **Zenodo DOI:** https://doi.org/10.5281/zenodo.21209973
- **Google Drive (Public POLYDIM Folder):** https://drive.google.com/drive/folders/1UwZz8s7isU4S30kQe1Ct8LtuKQFPmvMZ
- **YouTube EN Series:** [Video 1](https://youtu.be/Rn2igREFZ4k) | [Video 2](https://youtu.be/OJW6KAPg_J8) | **Video 3 (this video):** https://youtu.be/rdtxqnwGoKU | [EN Playlist](https://www.youtube.com/playlist?list=PLSBqsAlYqygc)

Author: **Ariel García Traba** — *Independent Research / POLYDIM-EinsofOS Research Initiative*.

#POLYDIM #PMTP #Mathesis #MVM #ArtificialIntelligence #AIAgents #OpenSource #Efficiency
"""
    PORTADA_MD.write_text(md, encoding="utf-8")


def main() -> int:
    data = json.loads(deck.RESULTS_PATH.read_text(encoding="utf-8"))
    build_thumbnail("es", data, THUMB_ES)
    build_thumbnail("en", data, THUMB_EN)

    manifest = {
        "es": build_video_for_lang("es", data, deck.ASSETS_ES, MP4_ES),
        "en": build_video_for_lang("en", data, deck.ASSETS_EN, MP4_EN),
        "thumb_es": str(THUMB_ES),
        "thumb_en": str(THUMB_EN),
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    write_portada_md(manifest, data)

    print(f"OK_THUMB_ES={THUMB_ES} ({THUMB_ES.stat().st_size} bytes)")
    print(f"OK_THUMB_EN={THUMB_EN} ({THUMB_EN.stat().st_size} bytes)")
    print(f"OK_MP4_ES={MP4_ES} ({manifest['es']['bytes']} bytes, {manifest['es']['duration_mmss']})")
    print(f"OK_MP4_EN={MP4_EN} ({manifest['en']['bytes']} bytes, {manifest['en']['duration_mmss']})")
    print(f"OK_MANIFEST={MANIFEST_PATH}")
    print(f"OK_PORTADA={PORTADA_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
