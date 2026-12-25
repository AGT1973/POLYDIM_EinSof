#!/usr/bin/env python3
"""
Upgrades E:\SUITE\docs\TESIS_DOCTORAL_TOMO_COMPLETO.md with:
  - Thematic integration of all 32 figures (7 custom vector SVGs + 25 curated PNGs/SVGs)
  - Structural fixes (duplicate 7.8 -> 7.9, Appendix A..G contiguous, local E:\ paths -> canonical)
  - Auto-generated Indice de Figuras, Indice de Tablas e Indice de Teoremas
  - Clickable <a href> hyperlinks on cover, body, and bibliography
  - International PhD Thesis HTML5 + MathML + inline SVG -> PDF compilation via Pandoc + Chrome Headless
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys

DOCS = pathlib.Path(r"E:\SUITE\docs")
MD_PATH = DOCS / "TESIS_DOCTORAL_TOMO_COMPLETO.md"
PDF_PATH = DOCS / "TESIS_DOCTORAL_TOMO_COMPLETO.pdf"
HTML_PATH = DOCS / "TESIS_DOCTORAL_TOMO_COMPLETO_INTL.html"
PANDOC = r"C:\Users\eluithi\AppData\Local\Pandoc\pandoc.EXE"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

txt = MD_PATH.read_text(encoding="utf-8", errors="replace")

# Strip previously injected blocks for idempotency
txt = re.sub(r"\n<!-- THESIS_FIG_START -->.*?<!-- THESIS_FIG_END -->\n", "\n", txt, flags=re.S)
txt = re.sub(r"\n## ÍNDICE DE FIGURAS, DIAGRAMAS Y ESQUEMAS VECTORIALES.*?(?=\n## GLOSARIO)", "\n", txt, flags=re.S)

# Structural fixes
txt = txt.replace(
    "### 7.8 Auditoría Externa Independiente de Rafael Lore Truninger",
    "### 7.9 Auditoría Externa Independiente de Rafael Lore Truninger",
)

# Fix Appendix C -> E skip cleanly (E->D, F->E, G->F, H->G) if Apéndice D is missing
if "### Apéndice D:" not in txt and "### Apéndice E:" in txt:
    txt = txt.replace("### Apéndice E:", "### Apéndice D:")
    txt = txt.replace("### Apéndice F:", "### Apéndice E:")
    txt = txt.replace("### Apéndice G:", "### Apéndice F:")
    txt = txt.replace("### Apéndice H:", "### Apéndice G:")
    txt = txt.replace("en Apéndice G y", "en Apéndice F y")

FIGURES_BY_SECTION = {
    "### 1.1 El Cuello de Botella": [
        ("thesis_figures/svg/svg_cap1_shannon_dpi_vs_pmtp.svg", "Figura 1.1",
         "Esquema comparativo del colapso por discretización 1D (Desigualdad de Procesamiento de Datos de Shannon) frente al transporte continuo zero-copy PMTP sobre $V_k(\\mathbb{R}^D)$."),
        ("thesis_figures/img/cap1_stiefel_vs_1d_collapse.png", "Figura 1.2",
         "Proyección geométrica del colapso unidimensional frente a la preservación de estructura ortogonal en la variedad de Stiefel."),
    ],
    "### 1.5 Metodología Experimental": [
        ("thesis_figures/img/cap1_cuello_botella_vs_pmtp.png", "Figura 1.3",
         "Desglose cuantitativo del cuello de botella de serialización 1D frente al bus de memoria compartida PMTP."),
        ("thesis_figures/img/cap1_crisis_token_vs_pmtp.png", "Figura 1.4",
         "Crisis de costo y latencia por tokenización intermedia frente a intercambio tensorial directo."),
        ("thesis_figures/img/cap1_desglose_latencias_silicio.png", "Figura 1.5",
         "Desglose de latencias medidas en silicio clásico por etapa de serialización y transporte."),
    ],
    "### 2.2 La Variedad de Stiefel": [
        ("thesis_figures/img/cap2_geometria_stiefel_procrustes.png", "Figura 2.1",
         "Geometría de la variedad de Stiefel $V_k(\\mathbb{R}^D)$ y alineamiento ortogonal de Procrustes entre subespacios."),
    ],
    "### 2.3 Taxonomía de Sistemas IPC": [
        ("thesis_figures/svg/svg_cap2_taxonomia_riemanniana.svg", "Figura 2.2",
         "Taxonomía comparada de retracciones riemannianas en $V_k(\\mathbb{R}^D)$ y protocolos de transporte IPC en memoria compartida."),
    ],
    "### 3.1 Lema 1 y Teorema 1": [
        ("thesis_figures/img/cap3_acumulador_neumaier.png", "Figura 3.1",
         "Esquema de sumación compensada de Neumaier (`Fast2Sum`) y preservación de bits bajos en alta dimensión."),
        ("thesis_figures/img/cap3_rescate_neumaier.png", "Figura 3.2",
         "Rescate numérico de precisión IEEE-754 mediante compensación de Neumaier frente a suma estándar no compensada."),
    ],
    "### 3.3 Teorema 2": [
        ("thesis_figures/svg/svg_cap3_stiefel_manifold_neumaier.svg", "Figura 3.3",
         "Esquema geométrico de la retracción polar de orden 4 (Newton-Schulz) sobre $V_k(\\mathbb{R}^D)$ y cota de Neumaier."),
        ("thesis_figures/img/cap3_retraccion_y_newton_schulz.png", "Figura 3.4",
         "Convergencia cuártica de Newton-Schulz pre-acondicionado respecto al defecto de isometría $\\|W^T W - I_k\\|_F$."),
        ("thesis_figures/img/cap3_comparativa_retraccion.png", "Figura 3.5",
         "Comparativa de estabilidad y costo computacional entre QR/MGS2, Cayley, Polar SVD y Newton-Schulz orden 4."),
        ("thesis_figures/img/cap3_stiefel_isometry.svg", "Figura 3.6",
         "Verificación vectorial de isometría en variedad de Stiefel tras múltiples pasos de retracción."),
    ],
    "### 4.1 Especificación Binaria Exacta": [
        ("thesis_figures/svg/svg_cap4_pmtp_64b_seqlock_mthc.svg", "Figura 4.1",
         "Arquitectura de silicio completa: Descriptor ABI v2.1 de 64 bytes alineado a caché y pipeline nativo `Mathesis MTHC`."),
        ("thesis_figures/img/cap4_anatomia_slab_64b.png", "Figura 4.2",
         "Anatomía campo por campo del descriptor `SLAB_ID` de 64 bytes con autenticación BLAKE2s-64."),
    ],
    "### 4.4 Protocolo de Concurrencia Seqlock": [
        ("thesis_figures/img/cap4_layout_slab_seqlock.png", "Figura 4.3",
         "Layout de memoria compartida `PmtpShmBus` v2.1 y máquina de estados del protocolo Seqlock multi-escritor/multi-lector."),
    ],
    "### 4.7 Compilador Vectorial Nativo": [
        ("thesis_figures/img/cap4_mathesis_pcc_architecture.png", "Figura 4.4",
         "Arquitectura del compilador `Mathesis MTHC` y puente de verificación formal."),
        ("thesis_figures/img/cap4_revolucion_mthc.png", "Figura 4.5",
         "Flujo pedagógico y nativo de `mthc.py` hacia binarios PE32+/ELF64 sin dependencias externas."),
    ],
    "### 5.2 Escalabilidad Dimensional": [
        ("thesis_figures/svg/svg_cap5_scaling_latency_bars.svg", "Figura 5.1",
         "Comparativa logarítmica de latencia mediana en $D = 4096$: PMTP Inmutable (2.77 µs) y Seqlock (~4.10 µs) frente a C-Pickle, TCP y JSON."),
    ],
    "### 5.3 Tabla Unificada": [
        ("thesis_figures/img/cap5_benchmark_head_to_head.png", "Figura 5.2",
         "Benchmark comparativo *head-to-head* en silicio clásico entre regímenes PMTP y líneas base de serialización."),
        ("thesis_figures/img/cap5_ahorro_kv_shm.png", "Figura 5.3",
         "Reducción de latencia y tráfico de memoria compartida en intercambio de estados KV/latentes."),
    ],
    "### 5.6 Inyección Latente Inter-Modelo": [
        ("thesis_figures/img/cap5_retencion_procrustes.png", "Figura 5.4",
         "Retención de alineamiento semántico y geométrico mediante mapeo ortogonal de Procrustes entre modelos heterogéneos."),
        ("thesis_figures/img/cap5_mathesis_disparador.png", "Figura 5.5",
         "Mecanismo de disparo nativo Mathesis (`<|mathesis|>`) y compuerta semántica de salida."),
    ],
    "### 6.9 Cosecha Masiva": [
        ("thesis_figures/img/cap6_heavy_hex_ruido_t1.png", "Figura 6.1",
         "Topología Heavy-Hexagonal de 156 qubits (IBM Heron r2) y perfil de decaimiento térmico $T_1$."),
        ("thesis_figures/img/cap6_ibm_gram_lines.svg", "Figura 6.2",
         "Evolución de curvas espectrales de matrices de Gram medidas en procesadores físicos IBM Heron."),
        ("thesis_figures/img/cap6_ibm_gram_matrices.svg", "Figura 6.3",
         "Estructura de matrices de Gram experimentales en hardware cuántico superconductor de 156 qubits."),
    ],
    "### 6.11 Reconfirmación Cruzada": [
        ("thesis_figures/svg/svg_cap6_nisq_heavy_hex_vs_einsof.svg", "Figura 6.4",
         "Desacople termodinámico (15 mK → 300 K), inversión dual TREX + Pauli-Lindblad y superioridad 19.985× del Teorema 29."),
        ("thesis_figures/img/cap6_einsofos_vs_cuantica_t29.png", "Figura 6.5",
         "Comparación empírica multi-hardware (Heron r2 vs. Eagle r3 vs. EinsofOS continuo) para circuitos profundos."),
    ],
    "### Apéndice D:": [
        ("thesis_figures/img/cap6_barren_plateau.svg", "Figura A.1",
         "Mitigación de *barren plateaus* observada en experimentos físicos sobre IBM Quantum Heron r2."),
    ],
    "### 7.1 Metodología de Auditoría": [
        ("thesis_figures/svg/svg_cap7_redteam_gates_architecture.svg", "Figura 7.1",
         "Compuerta de admisibilidad en 3 niveles (`.mth` → `St(k,D)` → `Gr(k,D)`) y verificación determinista `TALOS-ISA v2`."),
    ],
    "### 7.9 Auditoría Externa": [
        ("thesis_figures/img/cap7_limites_honestos.png", "Figura 7.2",
         "Frontera simétrica de límites negativos y cotas empíricas honestas reportadas tras las rondas de auditoría externa."),
    ],
    "### 8.4 Visión 2030": [
        ("thesis_figures/img/cap8_suite_pedagogica.png", "Figura 8.1",
         "Ecosistema pedagógico y de co-working humano-IA cero-barreras de la suite POLYDIM / EinsofOS."),
    ],
}

lines = txt.splitlines()
out_lines = []
inserted_figs = []
used_sections = set()

i = 0
while i < len(lines):
    line = lines[i]
    out_lines.append(line)
    matched_key = None
    for sec_prefix in FIGURES_BY_SECTION:
        if sec_prefix not in used_sections and line.startswith(sec_prefix):
            matched_key = sec_prefix
            break
    if matched_key:
        used_sections.add(matched_key)
        j = i + 1
        saw_content = False
        while j < len(lines):
            nxt = lines[j]
            if nxt.startswith("#"):
                break
            out_lines.append(nxt)
            if nxt.strip():
                saw_content = True
            elif saw_content:
                j += 1
                break
            j += 1
        out_lines.append("")
        out_lines.append("<!-- THESIS_FIG_START -->")
        for rel_path, fig_num, caption in FIGURES_BY_SECTION[matched_key]:
            full_p = DOCS / rel_path
            if full_p.exists():
                out_lines.append(f"![{fig_num}: {caption}]({rel_path})")
                out_lines.append("")
                out_lines.append(f"*{fig_num}: {caption}*")
                out_lines.append("")
                inserted_figs.append((fig_num, rel_path, caption))
        out_lines.append("<!-- THESIS_FIG_END -->")
        i = j
        continue
    i += 1

# Scan Theorems / Lemmas / Tables for formal indices
theorem_entries = []
for l in out_lines:
    if re.match(r"^#{2,3}\s+.*(Teorema|Lema|Principio|Anexo Teorema)", l):
        clean = re.sub(r"^#{2,3}\s+", "", l).strip()
        theorem_entries.append(clean)

table_entries = []
for idx_l, l in enumerate(out_lines):
    if re.match(r"^\s*\|.*\|\s*$", l) and idx_l + 1 < len(out_lines) and re.match(r"^\s*\|[\s:\-\|]+\|\s*$", out_lines[idx_l + 1]):
        # Find nearest previous heading or bold caption
        cap = "Tabla de datos"
        for k in range(idx_l - 1, max(0, idx_l - 8), -1):
            prev = out_lines[k].strip()
            if prev.startswith("#"):
                cap = re.sub(r"^#{1,4}\s+", "", prev)
                break
            if prev.startswith("**Tabla") or prev.startswith("Tabla "):
                cap = prev.strip("*")
                break
        table_entries.append(f"Tabla {len(table_entries)+1}: {cap}")

fig_index_lines = [
    "",
    "## ÍNDICE DE FIGURAS, DIAGRAMAS Y ESQUEMAS VECTORIALES",
    "",
]
for fig_num, rel_path, caption in inserted_figs:
    kind = "SVG Vectorial" if rel_path.endswith(".svg") else "Figura Alta Res."
    fig_index_lines.append(f"- **{fig_num}** ({kind}): {caption}")
fig_index_lines.extend(["", "### Índice de Teoremas, Lemas y Anexos Formales", ""])
for t in theorem_entries:
    fig_index_lines.append(f"- {t}")
fig_index_lines.extend(["", "### Índice de Tablas Empíricas y Especificaciones", ""])
for tb in table_entries:
    fig_index_lines.append(f"- {tb}")
fig_index_lines.append("")

final_lines = []
idx_inserted = False
for l in out_lines:
    if not idx_inserted and l.startswith("## GLOSARIO"):
        final_lines.extend(fig_index_lines)
        idx_inserted = True
    final_lines.append(l)

updated_md = "\n".join(final_lines) + "\n"
MD_PATH.write_text(updated_md, encoding="utf-8")
print(f"[OK] MD updated: {len(inserted_figs)} figures, {len(theorem_entries)} theorems, {len(table_entries)} tables")

# Compile MD -> HTML5 + MathML via Pandoc
body_html_path = DOCS / "_thesis_body_tmp.html"
cmd_pandoc = [
    PANDOC,
    str(MD_PATH),
    "-f", "markdown+tex_math_dollars+pipe_tables+fenced_code_blocks+autolink_bare_uris",
    "-t", "html5",
    "--mathml",
    "--toc",
    "--toc-depth=2",
    "-o", str(body_html_path),
]
res = subprocess.run(cmd_pandoc, capture_output=True, text=True, encoding="utf-8", errors="replace")
if res.returncode != 0:
    print("Pandoc error:", res.stderr)
    sys.exit(res.returncode)

body_html = body_html_path.read_text(encoding="utf-8", errors="replace")
body_html_path.unlink(missing_ok=True)

# Inline SVGs
def inline_svg_repl(m):
    src = m.group(1)
    alt = m.group(2) if m.lastindex >= 2 else ""
    svg_file = DOCS / src
    if svg_file.exists():
        svg_raw = re.sub(r"<\?xml[^>]*\?>", "", svg_file.read_text(encoding="utf-8", errors="replace")).strip()
        return f'<div class="svg-container" aria-label="{alt}">{svg_raw}</div>'
    return m.group(0)

body_html = re.sub(r'<img\s+[^>]*src="([^"]+\.svg)"[^>]*alt="([^"]*)"[^>]*/?>', inline_svg_repl, body_html, flags=re.I)
body_html = re.sub(r'<img\s+[^>]*src="([^"]+\.svg)"[^>]*/?>', inline_svg_repl, body_html, flags=re.I)

def abs_png_repl(m):
    src = m.group(1)
    if src.startswith(("http", "file://", "data:")):
        return m.group(0)
    return m.group(0).replace(f'src="{src}"', f'src="{(DOCS / src).resolve().as_uri()}"')

body_html = re.sub(r'<img\s+[^>]*src="([^"]+)"[^>]*/?>', abs_png_repl, body_html, flags=re.I)

# Autolink any remaining bare https:// URLs in HTML text nodes (outside href/src/tags)
def autolink_bare_urls(html_str):
    parts = re.split(r"(<[^>]+>)", html_str)
    in_a = False
    for idx, part in enumerate(parts):
        if part.startswith("<"):
            if re.match(r"^<a[\s>]", part, re.I):
                in_a = True
            elif re.match(r"^</a\s*>", part, re.I):
                in_a = False
        elif not in_a and "http" in part:
            parts[idx] = re.sub(
                r'(https?://[^\s<>"\'\)\],;]+)',
                r'<a href="\1">\1</a>',
                part,
            )
    return "".join(parts)

body_html = autolink_bare_urls(body_html)

intl_html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Tesis Doctoral — Optimización en Variedades de Stiefel, Transporte Zero-Copy PMTP y POLYDIM-EinsofOS</title>
<style>
  @page {{
    size: A4;
    margin: 24mm 20mm 24mm 26mm;
    @top-left {{
      content: "POLYDIM / EinsofOS — Monografía Técnica Doctoral";
      font-family: "Georgia", "Times New Roman", serif;
      font-size: 8.5pt;
      color: #64748B;
      border-bottom: 0.5pt solid #CBD5E1;
      padding-bottom: 3pt;
    }}
    @top-right {{
      content: "Ariel H. García Traba (2026)";
      font-family: "Georgia", "Times New Roman", serif;
      font-size: 8.5pt;
      color: #64748B;
      border-bottom: 0.5pt solid #CBD5E1;
      padding-bottom: 3pt;
    }}
    @bottom-center {{
      content: "Página " counter(page) " de " counter(pages);
      font-family: "Georgia", "Times New Roman", serif;
      font-size: 9pt;
      color: #475569;
    }}
  }}
  @page :first {{
    @top-left {{ content: none; }}
    @top-right {{ content: none; }}
    @bottom-center {{ content: none; }}
  }}
  body {{
    font-family: "Georgia", "Times New Roman", serif;
    font-size: 10.5pt;
    line-height: 1.48;
    color: #0F172A;
    text-align: justify;
    margin: 0;
    padding: 0;
  }}
  .cover-page {{
    page-break-after: always;
    display: flex;
    flex-direction: column;
    justify-content: center;
    min-height: 235mm;
    text-align: center;
    border: 1.5pt solid #0A2240;
    padding: 22mm 16mm;
    box-sizing: border-box;
    background: linear-gradient(180deg, #F8FAFC 0%, #FFFFFF 35%, #FFFFFF 100%);
  }}
  .cover-inst {{ font-size: 11pt; letter-spacing: 1.5pt; text-transform: uppercase; color: #0F766E; font-weight: bold; margin-bottom: 18mm; }}
  .cover-title {{ font-size: 20pt; line-height: 1.28; color: #0A2240; font-weight: bold; margin-bottom: 8mm; }}
  .cover-subtitle {{ font-size: 12.5pt; line-height: 1.4; color: #334155; font-style: italic; margin-bottom: 20mm; }}
  .cover-meta {{ font-size: 11pt; color: #1E293B; line-height: 1.7; border-top: 1pt solid #CBD5E1; border-bottom: 1pt solid #CBD5E1; padding: 8mm 0; margin: 0 auto 14mm auto; width: 88%; }}
  .cover-footer {{ font-size: 9.5pt; color: #475569; margin-top: auto; }}
  h1 {{ font-size: 16pt; color: #0A2240; border-bottom: 1.5pt solid #0A2240; padding-bottom: 4pt; margin-top: 22pt; margin-bottom: 10pt; page-break-before: always; break-before: page; page-break-after: avoid; text-align: left; }}
  h1:first-of-type {{ page-break-before: auto; break-before: auto; }}
  h2 {{ font-size: 13pt; color: #1E3A8A; border-bottom: 0.5pt solid #CBD5E1; padding-bottom: 2pt; margin-top: 16pt; margin-bottom: 7pt; page-break-after: avoid; text-align: left; }}
  h3 {{ font-size: 11.2pt; color: #0F766E; margin-top: 12pt; margin-bottom: 5pt; page-break-after: avoid; text-align: left; }}
  p {{ margin-top: 0; margin-bottom: 7pt; orphans: 3; widows: 3; }}
  ul, ol {{ margin-top: 3pt; margin-bottom: 8pt; padding-left: 18pt; }}
  li {{ margin-bottom: 3pt; }}
  blockquote {{ margin: 8pt 10pt; padding: 6pt 10pt; border-left: 3pt solid #0F766E; background: #F0FDFA; color: #134E4A; font-size: 9.8pt; break-inside: avoid; }}
  table {{ width: 100%; border-collapse: collapse; margin: 10pt 0; font-size: 8.8pt; break-inside: avoid; }}
  th {{ background-color: #0A2240; color: #FFFFFF; font-weight: bold; padding: 5pt 6pt; border: 0.5pt solid #0A2240; text-align: left; }}
  td {{ padding: 4pt 6pt; border: 0.5pt solid #CBD5E1; vertical-align: top; }}
  tr:nth-child(even) td {{ background-color: #F8FAFC; }}
  pre {{ background: #F1F5F9; border: 0.5pt solid #CBD5E1; border-left: 3pt solid #1E3A8A; padding: 7pt 9pt; font-family: "Consolas", "Courier New", monospace; font-size: 8.3pt; line-height: 1.35; white-space: pre-wrap; word-break: break-word; break-inside: avoid; }}
  code {{ font-family: "Consolas", "Courier New", monospace; font-size: 9pt; background: #F1F5F9; padding: 0.5pt 2.5pt; border-radius: 2pt; }}
  pre code {{ background: none; padding: 0; }}
  figure, .svg-container {{ margin: 10pt auto 4pt auto; text-align: center; break-inside: avoid; page-break-inside: avoid; }}
  img {{ max-width: 96%; max-height: 155mm; height: auto; display: block; margin: 8pt auto 3pt auto; border: 0.5pt solid #CBD5E1; border-radius: 3pt; break-inside: avoid; }}
  .svg-container svg {{ max-width: 98%; height: auto; display: block; margin: 0 auto; }}
  figcaption, p > em:only-child {{ display: block; text-align: center; font-size: 9pt; color: #334155; margin-bottom: 10pt; }}
  a {{ color: #1D4ED8; text-decoration: underline; word-break: break-all; }}
  nav#TOC {{ background: #F8FAFC; border: 0.8pt solid #CBD5E1; padding: 10pt 14pt; margin-bottom: 14pt; page-break-after: always; font-size: 9.5pt; }}
  nav#TOC::before {{ content: "TABLA DE CONTENIDOS"; display: block; font-weight: bold; font-size: 12pt; color: #0A2240; margin-bottom: 6pt; border-bottom: 1pt solid #0A2240; padding-bottom: 3pt; }}
  math {{ font-family: "Cambria Math", "Latin Modern Math", "STIX Two Math", serif; }}
</style>
</head>
<body>
<div class="cover-page">
  <div class="cover-inst">Independent Research &bull; POLYDIM-EinsofOS Research Initiative</div>
  <div class="cover-title">Optimización en Variedades de Stiefel, Transporte Inter-Modelo Zero-Copy (PMTP) y Ejecución Nativa Determinista sobre Silicio Clásico y Procesadores Cuánticos Superconductores</div>
  <div class="cover-subtitle">Monografía Técnica Doctoral &bull; Edición Internacional Ilustrada con Diagramas Vectoriales (SVG), Pruebas Formales y Auditoría Simétrica</div>
  <div class="cover-meta">
    <strong>Autor:</strong> Ariel H. García Traba<br>
    <strong>Afiliación:</strong> Independent Research / POLYDIM-EinsofOS Research Initiative<br>
    <strong>Repositorio Canónico:</strong> <a href="https://github.com/AGT1973/POLYDIM_EinSof">https://github.com/AGT1973/POLYDIM_EinSof</a><br>
    <strong>Google Scholar:</strong> <a href="https://scholar.google.com/citations?user=pKJ-5UwAAAAJ">https://scholar.google.com/citations?user=pKJ-5UwAAAAJ</a><br>
    <strong>Preprint SSRN:</strong> <a href="https://ssrn.com/abstract=7742539">https://ssrn.com/abstract=7742539</a><br>
    <strong>Edición:</strong> Diciembre 2026 (Actualizada al 24/12/2026 — Teoremas 1–37 + 32 Figuras)
  </div>
  <div class="cover-footer">
    Investigación privada y autofinanciada &bull; Verificación empírica en silicio clásico (Node 1 / ALADIN) y QPU IBM Heron r2 / Eagle r3<br>
    Documento compilado con estilo editorial internacional (A4, MathML nativo, SVG vectorial, hipervínculos verificados)
  </div>
</div>
{body_html}
</body>
</html>
"""

HTML_PATH.write_text(intl_html, encoding="utf-8")

cmd_chrome = [
    CHROME,
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--allow-file-access-from-files",
    "--no-pdf-header-footer",
    f"--print-to-pdf={PDF_PATH}",
    HTML_PATH.resolve().as_uri(),
]
res_pdf = subprocess.run(cmd_chrome, capture_output=True, text=True, timeout=120)
if res_pdf.returncode != 0 or not PDF_PATH.exists():
    print("Chrome PDF error:", res_pdf.stderr)
    sys.exit(1)

import pymupdf
pdf_doc = pymupdf.open(str(PDF_PATH))
n_pages = len(pdf_doc)
n_imgs = sum(len(p.get_images()) for p in pdf_doc)
ext_uris = set()
int_links = 0
for p in pdf_doc:
    for l in p.get_links():
        if "uri" in l:
            ext_uris.add(l["uri"])
        else:
            int_links += 1
empty_pages = [i+1 for i, p in enumerate(pdf_doc) if len(p.get_text().strip()) < 20 and len(p.get_images()) == 0]
pdf_doc.close()
print(f"[OK] Compiled PDF: {PDF_PATH} | Size: {PDF_PATH.stat().st_size/1024:.1f} KB | Pages: {n_pages} | Empty: {empty_pages} | Raster: {n_imgs} | InternalLinks: {int_links} | ExternalURIs: {len(ext_uris)}")
for u in sorted(ext_uris)[:10]:
    print("  URI:", u)
