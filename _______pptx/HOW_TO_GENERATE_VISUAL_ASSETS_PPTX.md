# Cómo Generar las Imágenes HD (1920×1080) para el Próximo PPTX

Receta reutilizable extraída de [`generate_visual_assets.py`](file:///E:/Polydim_2027_core/codegeist_2026_polydim_forge/scripts/generate_visual_assets.py) (Codegeist 2026) y empaquetada en [`pptx_visual_theme.py`](file:///E:/SUITE/_______pptx/_PLANTILLA_VISUAL_ASSETS/pptx_visual_theme.py).

## 1. Stack y Resolución
- **Motor:** Python + `matplotlib` (`matplotlib.use("Agg")`, sin ventana gráfica) + `FancyBboxPatch` + `FancyArrowPatch` + `numpy`.
- **Lienzo 16:9 exacto:** `figsize=(19.2, 10.8)`, `dpi=100` → salida `1920×1080 px` (calza 1:1 en slides PowerPoint `13.333" × 7.5"` sin reescalado ni pixelado).
- **Tipografía:** `plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI"]`.

## 2. Paleta Oficial POLYDIM Dark Mode
- `BG = "#0B1220"` (fondo global)
- `CARD = "#131F35"` (tarjetas y barra de cabecera)
- `CARD_ALT = "#182640"` (tarjetas destacadas / leyendas)
- `BORDER = "#2B3E63"` (bordes y grillas)
- `BLUE = "#3B82F6"` | `CYAN = "#06B6D4"` | `GREEN = "#10B981"` | `RED = "#EF4444"` | `AMBER = "#F59E0B"` | `PURPLE = "#8B5CF6"`
- `TEXT = "#F8FAFC"` | `MUTED = "#94A3B8"`

## 3. Las 4 Láminas Base del Estilo
1. **Arquitectura en columnas (`01_*`):** 3–4 columnas con `draw_box(..., badge="...")` conectadas con `arrow(...)` horizontal.
2. **Flujo secuencial / Compuertas (`02_*`):** Tarjetas verticales/horizontales con barra superior de título + badge de estado (`PASS` verde, `REJECT` rojo/ámbar).
3. **Gráficos empíricos reales (`03_*`):** Múltiples `fig.add_axes([...])` sobre el mismo lienzo leyendo directo de `.json`/`.log` (barras logarítmicas + líneas de latencia + panel tabla de casos).
4. **Mockup UI + Casos (`04_*`):** Caja principal izquierda tipo terminal/UI (`CARD_ALT`) + 2 tarjetas a la derecha.

## 4. Cómo Usarlo en el Próximo `.pptx`
```python
from pathlib import Path
from pptx_visual_theme import new_canvas, draw_box, arrow, slides_to_pptx, PALETTE

fig, ax = new_canvas("Título del Slide", "Subtítulo técnico", tag="POLYDIM-EINSOF | 2026")
draw_box(ax, 60, 140, 860, 740, "Bloque A", ["Línea 1", "Línea 2"], edge=PALETTE["CYAN"], badge="PASO 1")
draw_box(ax, 1000, 140, 860, 740, "Bloque B", ["Resultado verificado"], edge=PALETTE["GREEN"], badge="PASO 2")
arrow(ax, 925, 510, 995, 510, PALETTE["CYAN"])
fig.savefig("slide_01.png", facecolor=PALETTE["BG"])

slides_to_pptx([Path("slide_01.png")], Path("MI_PROXIMO_DECK.pptx"))
```
- **Regla 16.1:** Separar siempre **Nivel Alto** (impacto en 30 s) y **Nivel Bajo** (métricas/código/silicio) en bloques o láminas distintas.
- **Audio/Video:** El `.mp4` introductorio (`30 s`) se generó encadenando estos mismos PNG `1920×1080` con transiciones suaves vía `ffmpeg` / pipeline en `E:\SUITE\_______pptx`.
