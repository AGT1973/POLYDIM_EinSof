#!/usr/bin/env python3
"""Reusable 1920x1080 Matplotlib visual theme & PPTX embedder for E:\\SUITE\\_______pptx."""

from pathlib import Path
from typing import Iterable, Sequence

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

PALETTE = {
    "BG": "#0B1220",
    "CARD": "#131F35",
    "CARD_ALT": "#182640",
    "BORDER": "#2B3E63",
    "BLUE": "#3B82F6",
    "CYAN": "#06B6D4",
    "GREEN": "#10B981",
    "RED": "#EF4444",
    "AMBER": "#F59E0B",
    "PURPLE": "#8B5CF6",
    "TEXT": "#F8FAFC",
    "MUTED": "#94A3B8",
}

plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI"]
plt.rcParams["axes.edgecolor"] = PALETTE["BORDER"]


def new_canvas(title: str, subtitle: str, tag: str = "POLYDIM-EINSOF"):
    """Create a 1920x1080 (16:9) dark-mode slide canvas with header bar."""
    fig = plt.figure(figsize=(19.2, 10.8), dpi=100, facecolor=PALETTE["BG"])
    ax = fig.add_axes([0, 0, 1, 1], facecolor=PALETTE["BG"])
    ax.set_xlim(0, 1920)
    ax.set_ylim(0, 1080)
    ax.axis("off")

    ax.add_patch(
        FancyBboxPatch(
            (40, 965),
            1840,
            82,
            boxstyle="round,pad=0.3,rounding_size=14",
            facecolor=PALETTE["CARD"],
            edgecolor=PALETTE["BORDER"],
            linewidth=1.8,
        )
    )
    ax.text(72, 1018, title, color=PALETTE["TEXT"], fontsize=25, fontweight="bold", va="center")
    ax.text(72, 984, subtitle, color=PALETTE["CYAN"], fontsize=13.5, va="center")
    ax.text(1848, 1002, tag, color=PALETTE["MUTED"], fontsize=12.5, ha="right", va="center")
    return fig, ax


def draw_box(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    lines: Sequence[str],
    edge: str = PALETTE["BLUE"],
    fill: str = PALETTE["CARD"],
    title_color: str = PALETTE["TEXT"],
    badge: str | None = None,
    badge_color: str = PALETTE["BLUE"],
    line_step: float = 26,
):
    """Draw a rounded card with optional badge pill and bullet/body lines."""
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.3,rounding_size=14",
            facecolor=fill,
            edgecolor=edge,
            linewidth=2.2,
        )
    )
    if badge:
        bw = max(95, len(badge) * 10.5 + 24)
        ax.add_patch(
            FancyBboxPatch(
                (x + 22, y + h - 42),
                bw,
                26,
                boxstyle="round,pad=0.2,rounding_size=8",
                facecolor=badge_color,
                edgecolor="none",
            )
        )
        ax.text(
            x + 22 + bw / 2,
            y + h - 29,
            badge,
            color="#FFFFFF",
            fontsize=10.5,
            fontweight="bold",
            ha="center",
            va="center",
        )
        ax.text(x + 22, y + h - 66, title, color=title_color, fontsize=15.5, fontweight="bold", va="center")
        cur_y = y + h - 98
    else:
        ax.text(x + 22, y + h - 34, title, color=title_color, fontsize=15.5, fontweight="bold", va="center")
        cur_y = y + h - 72

    for line in lines:
        ax.text(x + 22, cur_y, line, color=PALETTE["MUTED"], fontsize=12, va="top")
        cur_y -= line_step


def arrow(ax, x1: float, y1: float, x2: float, y2: float, color: str = PALETTE["CYAN"]):
    """Draw a clean vector arrow between two coordinates."""
    arr = FancyArrowPatch(
        (x1, y1),
        (x2, y2),
        arrowstyle="-|>",
        mutation_scale=22,
        linewidth=2.6,
        color=color,
        shrinkA=4,
        shrinkB=4,
    )
    ax.add_patch(arr)


def slides_to_pptx(png_paths: Iterable[Path], out_pptx: Path):
    """Embed 1920x1080 PNG slides into a 16:9 PowerPoint deck (13.333 x 7.5 in)."""
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    for p in png_paths:
        slide = prs.slides.add_slide(blank)
        slide.shapes.add_picture(str(p), Inches(0), Inches(0), width=prs.slide_width, height=prs.slide_height)
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return out_pptx
