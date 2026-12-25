#!/usr/bin/env python3
"""Organize curated thesis PNG/SVG assets by chapter and generate 7 custom vector SVGs."""
import os
import pathlib
import shutil

OUT = pathlib.Path(r"E:\SUITE\docs\thesis_figures")
(OUT / "svg").mkdir(parents=True, exist_ok=True)
(OUT / "img").mkdir(parents=True, exist_ok=True)

src_gen = pathlib.Path(r"E:\POLYDIM_EINSOF\01_investigacion\TESIS_DOCTORAL_250P_DUAL_EDITION\FIGURES_GENERATED")
src_fig = pathlib.Path(r"E:\SUITE\docs\figures")
src_diag = pathlib.Path(r"E:\SUITE\docs\diagrams")
src_raf = pathlib.Path(r"E:\SUITE\docs\assets_intro_rafael")

copies = [
    # Cap 1
    (src_diag / "fig1_stiefel_vs_1d_collapse.png", "cap1_stiefel_vs_1d_collapse.png"),
    (src_gen / "fig1_1_cuello_de_botella_vs_pmtp.png", "cap1_cuello_botella_vs_pmtp.png"),
    (src_gen / "cs1_1_crisis_token_vs_pmtp.png", "cap1_crisis_token_vs_pmtp.png"),
    (src_gen / "cs1_2_desglose_latencias_silicio.png", "cap1_desglose_latencias_silicio.png"),
    # Cap 2 & 3
    (src_gen / "fig1_2_geometria_stiefel_procrustes.png", "cap2_geometria_stiefel_procrustes.png"),
    (src_gen / "fig2_1_retraccion_y_newton_schulz.png", "cap3_retraccion_y_newton_schulz.png"),
    (src_gen / "fig2_2_acumulador_neumaier.png", "cap3_acumulador_neumaier.png"),
    (src_gen / "cs2_1_comparativa_algoritmos_retraccion.png", "cap3_comparativa_retraccion.png"),
    (src_gen / "cs2_2_rescate_precision_neumaier.png", "cap3_rescate_neumaier.png"),
    (src_fig / "graph_03_stiefel_isometry.svg", "cap3_stiefel_isometry.svg"),
    # Cap 4
    (src_gen / "fig3_1_layout_slab_y_seqlock.png", "cap4_layout_slab_seqlock.png"),
    (src_gen / "cs3_1_anatomia_slab_id_64bytes.png", "cap4_anatomia_slab_64b.png"),
    (src_diag / "fig2_mathesis_pcc_architecture.png", "cap4_mathesis_pcc_architecture.png"),
    (src_gen / "cs7_1_revolucion_pedagogica_mthc.png", "cap4_revolucion_mthc.png"),
    # Cap 5
    (src_gen / "fig6_1_benchmark_head_to_head.png", "cap5_benchmark_head_to_head.png"),
    (src_gen / "fig4_1_retencion_procrustes.png", "cap5_retencion_procrustes.png"),
    (src_raf / "grafico1_ahorro_kv_shm.png", "cap5_ahorro_kv_shm.png"),
    (src_raf / "grafico2_mathesis_y_disparador.png", "cap5_mathesis_disparador.png"),
    # Cap 6
    (src_gen / "fig5_1_heavy_hex_y_ruido_t1.png", "cap6_heavy_hex_ruido_t1.png"),
    (src_gen / "cs5_3_einsofos_vs_cuantica_regla19_2.png", "cap6_einsofos_vs_cuantica_t29.png"),
    (src_fig / "graph_02_barren_plateau.svg", "cap6_barren_plateau.svg"),
    (src_fig / "graph_04_ibm_gram_lines.svg", "cap6_ibm_gram_lines.svg"),
    (src_fig / "graph_04_ibm_gram_matrices.svg", "cap6_ibm_gram_matrices.svg"),
    # Cap 7 & 8
    (src_raf / "grafico3_limites_honestos.png", "cap7_limites_honestos.png"),
    (src_gen / "fig7_1_suite_pedagogica_cero_barreras.png", "cap8_suite_pedagogica.png"),
]

copied = 0
for src, dst_name in copies:
    if src.exists():
        shutil.copy2(src, OUT / "img" / dst_name)
        copied += 1
    else:
        print("MISSING:", src)
print(f"Copied {copied}/{len(copies)} existing figures to {OUT / 'img'}")

svgs = {}

svgs["svg_cap1_shannon_dpi_vs_pmtp.svg"] = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 340" width="100%" font-family="Segoe UI, Arial, sans-serif">
  <defs>
    <marker id="arrRed" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#B91C1C"/>
    </marker>
    <marker id="arrTeal" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F766E"/>
    </marker>
  </defs>
  <rect x="0" y="0" width="920" height="340" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="460" y="28" text-anchor="middle" font-size="15" font-weight="bold" fill="#0F172A">Arquitectura Comparada: Colapso por Discretización 1D (DPI) vs. Transporte Continuo PMTP</text>

  <rect x="24" y="48" width="872" height="122" rx="8" fill="#FEF2F2" stroke="#FCA5A5" stroke-width="1.2"/>
  <text x="40" y="70" font-size="12" font-weight="bold" fill="#991B1B">A. Paradigma Convencional (Serialización 1D: JSON / Texto / Tokenización)</text>

  <rect x="42" y="84" width="160" height="68" rx="6" fill="#FFFFFF" stroke="#64748B"/>
  <text x="122" y="108" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#0F172A">Estado Latente X</text>
  <text x="122" y="125" text-anchor="middle" font-size="10.5" fill="#334155">D = 4096 (FP64)</text>
  <text x="122" y="141" text-anchor="middle" font-size="10" fill="#0F766E">32,768 Bytes exactos</text>

  <line x1="202" y1="118" x2="246" y2="118" stroke="#B91C1C" stroke-width="2" marker-end="url(#arrRed)"/>

  <rect x="250" y="84" width="185" height="68" rx="6" fill="#FEE2E2" stroke="#DC2626" stroke-width="1.5"/>
  <text x="342" y="106" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#991B1B">Cuello de Botella 1D</text>
  <text x="342" y="123" text-anchor="middle" font-size="10" fill="#7F1D1D">Discretización / JSON / UTF-8</text>
  <text x="342" y="139" text-anchor="middle" font-size="10" font-weight="bold" fill="#B91C1C">I(X;Z) ≤ H(T) (Pérdida DPI)</text>

  <line x1="435" y1="118" x2="480" y2="118" stroke="#B91C1C" stroke-width="2" marker-end="url(#arrRed)"/>

  <rect x="484" y="84" width="175" height="68" rx="6" fill="#FFFFFF" stroke="#DC2626"/>
  <text x="571" y="108" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#991B1B">Sobrecarga de Parseo</text>
  <text x="571" y="125" text-anchor="middle" font-size="10" fill="#475569">JSON: ~5,421 µs | TCP: ~2,925 µs</text>
  <text x="571" y="141" text-anchor="middle" font-size="10" fill="#991B1B">Alto consumo de tokens</text>

  <line x1="659" y1="118" x2="704" y2="118" stroke="#B91C1C" stroke-width="2" marker-end="url(#arrRed)"/>

  <rect x="708" y="84" width="170" height="68" rx="6" fill="#FFFFFF" stroke="#64748B"/>
  <text x="793" y="108" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#0F172A">Modelo Receptor</text>
  <text x="793" y="125" text-anchor="middle" font-size="10" fill="#991B1B">Re-embedding imperfecto</text>
  <text x="793" y="141" text-anchor="middle" font-size="10" fill="#7F1D1D">Deriva ortogonal acumulada</text>

  <rect x="24" y="186" width="872" height="134" rx="8" fill="#F0FDFA" stroke="#5EEAD4" stroke-width="1.5"/>
  <text x="40" y="208" font-size="12" font-weight="bold" fill="#0F766E">B. Paradigma POLYDIM / PMTP (Memoria Compartida Zero-Copy en Variedad de Stiefel)</text>

  <rect x="42" y="224" width="160" height="76" rx="6" fill="#FFFFFF" stroke="#0F766E" stroke-width="1.5"/>
  <text x="122" y="246" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#0F172A">Estado Latente W</text>
  <text x="122" y="263" text-anchor="middle" font-size="10.5" fill="#0F766E">W ∈ V_k(ℝ^D), D = 4096</text>
  <text x="122" y="280" text-anchor="middle" font-size="10" fill="#334155">||WᵀW - I_k||_F ≤ 10⁻¹⁵</text>

  <line x1="202" y1="262" x2="246" y2="262" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arrTeal)"/>

  <rect x="250" y="224" width="195" height="76" rx="6" fill="#CCFBF1" stroke="#0D9488" stroke-width="1.5"/>
  <text x="347" y="246" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#134E4A">PmtpShmBus v2.1 (SHM)</text>
  <text x="347" y="263" text-anchor="middle" font-size="10" fill="#115E59">Descriptor ABI 64B + Seqlock</text>
  <text x="347" y="280" text-anchor="middle" font-size="10" font-weight="bold" fill="#0F766E">Integridad BLAKE2s-64 (0 copias)</text>

  <line x1="445" y1="262" x2="489" y2="262" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arrTeal)"/>

  <rect x="493" y="224" width="175" height="76" rx="6" fill="#FFFFFF" stroke="#0D9488"/>
  <text x="580" y="246" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#0F172A">Latencia Medida</text>
  <text x="580" y="263" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#0F766E">~2.77 µs (mediana)</text>
  <text x="580" y="280" text-anchor="middle" font-size="10" fill="#334155">1,957× vs JSON | 1,056× vs TCP</text>

  <line x1="668" y1="262" x2="704" y2="262" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arrTeal)"/>

  <rect x="708" y="224" width="170" height="76" rx="6" fill="#FFFFFF" stroke="#0F766E" stroke-width="1.5"/>
  <text x="793" y="246" text-anchor="middle" font-size="11.5" font-weight="bold" fill="#0F172A">Modelo Receptor</text>
  <text x="793" y="263" text-anchor="middle" font-size="10" fill="#0F766E">Fidelidad bit a bit exacta</text>
  <text x="793" y="280" text-anchor="middle" font-size="10" fill="#134E4A">0 tokens intermedios</text>
</svg>'''

svgs["svg_cap2_taxonomia_riemanniana.svg"] = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 310" width="100%" font-family="Segoe UI, Arial, sans-serif">
  <rect x="0" y="0" width="920" height="310" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="460" y="28" text-anchor="middle" font-size="15" font-weight="bold" fill="#0F172A">Taxonomía de Retracciones en la Variedad de Stiefel V_k(ℝ^D) y Transporte IPC</text>

  <rect x="24" y="48" width="424" height="240" rx="8" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="236" y="72" text-anchor="middle" font-size="13" font-weight="bold" fill="#1E3A8A">1. Métodos de Retracción en V_k(ℝ^D)</text>
  <rect x="42" y="88" width="388" height="42" rx="5" fill="#EFF6FF" stroke="#BFDBFE"/>
  <text x="54" y="106" font-size="11" font-weight="bold" fill="#1E40AF">QR / MGS2 (Gram-Schmidt Modificado Doble)</text>
  <text x="54" y="122" font-size="10" fill="#334155">Dependiente del orden de columnas • No equivariante bajo O(k)</text>

  <rect x="42" y="138" width="388" height="42" rx="5" fill="#EFF6FF" stroke="#BFDBFE"/>
  <text x="54" y="156" font-size="11" font-weight="bold" fill="#1E40AF">Transformada de Cayley</text>
  <text x="54" y="172" font-size="10" fill="#334155">Requiere inversión matricial O(D³) • Singularidad en autovalores -1</text>

  <rect x="42" y="188" width="388" height="42" rx="5" fill="#EFF6FF" stroke="#BFDBFE"/>
  <text x="54" y="206" font-size="11" font-weight="bold" fill="#1E40AF">Polar Exacta vía SVD</text>
  <text x="54" y="222" font-size="10" fill="#334155">Óptima en Frobenius • Costosa en tiempo real (cuello en GPU/CPU)</text>

  <rect x="42" y="238" width="388" height="42" rx="5" fill="#CCFBF1" stroke="#0F766E" stroke-width="1.5"/>
  <text x="54" y="256" font-size="11" font-weight="bold" fill="#134E4A">Newton-Schulz Orden 4 + Pre-acond. Frobenius (POLYDIM)</text>
  <text x="54" y="272" font-size="10" fill="#0F766E">Solo GEMM • Convergencia cuártica • ||WᵀW - I_k||_F ≤ 10⁻¹⁵</text>

  <rect x="472" y="48" width="424" height="240" rx="8" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="684" y="72" text-anchor="middle" font-size="13" font-weight="bold" fill="#0F766E">2. Taxonomía de Transporte IPC (D = 4096)</text>

  <rect x="490" y="88" width="388" height="42" rx="5" fill="#FEF2F2" stroke="#FECACA"/>
  <text x="502" y="106" font-size="11" font-weight="bold" fill="#991B1B">JSON / Texto UTF-8</text>
  <text x="502" y="122" font-size="10" fill="#7F1D1D">Serialización 1D destructiva • ~5,421 µs • Pérdida de precisión</text>

  <rect x="490" y="138" width="388" height="42" rx="5" fill="#FFFBEB" stroke="#FDE68A"/>
  <text x="502" y="156" font-size="11" font-weight="bold" fill="#92400E">Sockets TCP Loopback / gRPC</text>
  <text x="502" y="172" font-size="10" fill="#78350F">Copia kernel-space + pila de red • ~2,925 µs</text>

  <rect x="490" y="188" width="388" height="42" rx="5" fill="#EFF6FF" stroke="#BFDBFE"/>
  <text x="502" y="206" font-size="11" font-weight="bold" fill="#1E40AF">C-Pickle / Demonios SHM (Plasma / Ray)</text>
  <text x="502" y="222" font-size="10" fill="#334155">Requiere broker/GC externo • C-Pickle ~13.9 µs sin Seqlock ni MAC</text>

  <rect x="490" y="238" width="388" height="42" rx="5" fill="#CCFBF1" stroke="#0F766E" stroke-width="1.5"/>
  <text x="502" y="256" font-size="11" font-weight="bold" fill="#134E4A">PmtpShmBus v2.1 (Zero-Copy + BLAKE2s-64)</text>
  <text x="502" y="272" font-size="10" fill="#0F766E">Sin daemon • ~2.77 µs (Inmutable) • Libre de lecturas desgarradas</text>
</svg>'''

svgs["svg_cap3_stiefel_manifold_neumaier.svg"] = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 320" width="100%" font-family="Segoe UI, Arial, sans-serif">
  <defs>
    <marker id="arr2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#1E3A8A"/>
    </marker>
  </defs>
  <rect x="0" y="0" width="920" height="320" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="460" y="28" text-anchor="middle" font-size="15" font-weight="bold" fill="#0F172A">Geometría de Retracción Polar en V_k(ℝ^D) y Compensación Numérica de Neumaier</text>

  <rect x="24" y="48" width="430" height="252" rx="8" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="239" y="70" text-anchor="middle" font-size="12.5" font-weight="bold" fill="#1E3A8A">A. Retracción Polar de Orden 4 sobre V_k(ℝ^D)</text>
  <path d="M 60 245 Q 235 130 415 245" fill="none" stroke="#0F766E" stroke-width="3.5"/>
  <path d="M 60 245 Q 235 130 415 245 L 415 275 L 60 275 Z" fill="#CCFBF1" opacity="0.45"/>
  <text x="239" y="268" text-anchor="middle" font-size="11" font-weight="bold" fill="#134E4A">Variedad de Stiefel V_k(ℝ^D) = { W ∈ ℝ^(D×k) : WᵀW = I_k }</text>

  <circle cx="170" cy="197" r="6" fill="#0F766E"/>
  <text x="155" y="218" font-size="11" font-weight="bold" fill="#0F766E">W_t</text>

  <line x1="170" y1="197" x2="295" y2="120" stroke="#1E3A8A" stroke-width="2" stroke-dasharray="5,3" marker-end="url(#arr2)"/>
  <circle cx="298" cy="118" r="5" fill="#B45309"/>
  <text x="308" y="118" font-size="11" font-weight="bold" fill="#B45309">Z_0 = W_t - η∇_R f</text>

  <path d="M 298 118 Q 310 165 292 195" fill="none" stroke="#DC2626" stroke-width="2.2" marker-end="url(#arr2)"/>
  <circle cx="292" cy="197" r="6" fill="#0F766E"/>
  <text x="304" y="214" font-size="11" font-weight="bold" fill="#0F766E">W_{t+1} = R_W(Z_0)</text>
  <text x="320" y="158" font-size="10" fill="#DC2626">Newton-Schulz</text>
  <text x="320" y="171" font-size="10" fill="#DC2626">(Orden 4)</text>

  <rect x="470" y="48" width="426" height="252" rx="8" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="683" y="70" text-anchor="middle" font-size="12.5" font-weight="bold" fill="#0F766E">B. Sumación Compensada de Neumaier (Teorema 1)</text>

  <rect x="492" y="90" width="382" height="52" rx="6" fill="#FEF2F2" stroke="#FCA5A5"/>
  <text x="506" y="110" font-size="11" font-weight="bold" fill="#991B1B">Suma Estándar IEEE-754 (Sin Compensación)</text>
  <text x="506" y="128" font-size="10" fill="#7F1D1D">Error crece como O(D·ε_mach) → Cancelación catastrófica en D ≥ 10⁶</text>

  <rect x="492" y="156" width="382" height="68" rx="6" fill="#EFF6FF" stroke="#3B82F6"/>
  <text x="506" y="176" font-size="11" font-weight="bold" fill="#1E40AF">Algoritmo Fast2Sum / Neumaier</text>
  <text x="506" y="194" font-size="10.5" fill="#0F172A">t = s + x_i ;  c += (|s| ≥ |x_i|) ? (s - t) + x_i : (x_i - t) + s</text>
  <text x="506" y="212" font-size="10" fill="#1E3A8A">Preserva los bits bajos perdidos en el término de compensación c</text>

  <rect x="492" y="236" width="382" height="50" rx="6" fill="#CCFBF1" stroke="#0F766E" stroke-width="1.5"/>
  <text x="506" y="256" font-size="11" font-weight="bold" fill="#134E4A">Cota Garantizada en Productos Internos (WᵀW)</text>
  <text x="506" y="274" font-size="10.5" fill="#0F766E">Defecto de isometría ||WᵀW - I_k||_F ≤ 10⁻¹⁵ (precisión de máquina)</text>
</svg>'''

svgs["svg_cap4_pmtp_64b_seqlock_mthc.svg"] = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 330" width="100%" font-family="Segoe UI, Arial, sans-serif">
  <defs>
    <marker id="arr3" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F172A"/>
    </marker>
  </defs>
  <rect x="0" y="0" width="920" height="330" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="460" y="26" text-anchor="middle" font-size="15" font-weight="bold" fill="#0F172A">Arquitectura de Silicio: Descriptor ABI v2.1 (64 Bytes), Seqlock y Compilador Mathesis MTHC</text>

  <rect x="24" y="42" width="872" height="114" rx="8" fill="#FFFFFF" stroke="#64748B"/>
  <text x="40" y="64" font-size="12" font-weight="bold" fill="#1E3A8A">1. Layout Binario del Descriptor ABI v2.1 (64 Bytes — 1 Línea de Caché x86_64)</text>

  <rect x="40" y="76" width="110" height="64" fill="#DBEAFE" stroke="#2563EB"/>
  <text x="95" y="98" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#1E3A8A">magic + ver</text>
  <text x="95" y="114" text-anchor="middle" font-size="9.5" fill="#334155">0x00..0x07 (8B)</text>
  <text x="95" y="129" text-anchor="middle" font-size="9" fill="#1E40AF">"PMTP" v2.1</text>

  <rect x="150" y="76" width="130" height="64" fill="#CCFBF1" stroke="#0D9488"/>
  <text x="215" y="98" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#134E4A">seq_counter</text>
  <text x="215" y="114" text-anchor="middle" font-size="9.5" fill="#334155">0x08..0x0F (8B)</text>
  <text x="215" y="129" text-anchor="middle" font-size="9" fill="#0F766E">Par=estable / Impar=escritura</text>

  <rect x="280" y="76" width="130" height="64" fill="#FEF3C7" stroke="#D97706"/>
  <text x="345" y="98" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#92400E">shape (D, k)</text>
  <text x="345" y="114" text-anchor="middle" font-size="9.5" fill="#334155">0x10..0x1F (16B)</text>
  <text x="345" y="129" text-anchor="middle" font-size="9" fill="#B45309">dtype + flags + dims</text>

  <rect x="410" y="76" width="150" height="64" fill="#E0E7FF" stroke="#4F46E5"/>
  <text x="485" y="98" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#3730A3">payload_offset/len</text>
  <text x="485" y="114" text-anchor="middle" font-size="9.5" fill="#334155">0x20..0x2F (16B)</text>
  <text x="485" y="129" text-anchor="middle" font-size="9" fill="#4338CA">Alineado 64B AVX2/512</text>

  <rect x="560" y="76" width="160" height="64" fill="#DCFCE7" stroke="#16A34A"/>
  <text x="640" y="98" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#166534">blake2s_64_mac</text>
  <text x="640" y="114" text-anchor="middle" font-size="9.5" fill="#334155">0x30..0x37 (8B)</text>
  <text x="640" y="129" text-anchor="middle" font-size="9" fill="#15803D">Anti-TOCTOU / Integridad</text>

  <rect x="720" y="76" width="160" height="64" fill="#F1F5F9" stroke="#64748B"/>
  <text x="800" y="98" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#0F172A">epoch / crc_pad</text>
  <text x="800" y="114" text-anchor="middle" font-size="9.5" fill="#334155">0x38..0x3F (8B)</text>
  <text x="800" y="129" text-anchor="middle" font-size="9" fill="#475569">Validado CI multi-OS</text>

  <rect x="24" y="172" width="872" height="140" rx="8" fill="#FFFFFF" stroke="#64748B"/>
  <text x="40" y="194" font-size="12" font-weight="bold" fill="#0F766E">2. Pipeline Nativo de Compilación Mathesis MTHC v1.4 (Zero-Runtime / PE32+ &amp; ELF64)</text>

  <rect x="40" y="212" width="165" height="80" rx="6" fill="#EFF6FF" stroke="#2563EB"/>
  <text x="122" y="236" text-anchor="middle" font-size="11" font-weight="bold" fill="#1E3A8A">Código .mth / AST</text>
  <text x="122" y="254" text-anchor="middle" font-size="9.5" fill="#334155">Invariantes Stiefel</text>
  <text x="122" y="270" text-anchor="middle" font-size="9.5" fill="#334155">o MathesisDuckVM</text>

  <line x1="205" y1="252" x2="245" y2="252" stroke="#0F172A" stroke-width="2" marker-end="url(#arr3)"/>

  <rect x="249" y="212" width="185" height="80" rx="6" fill="#CCFBF1" stroke="#0D9488"/>
  <text x="341" y="236" text-anchor="middle" font-size="11" font-weight="bold" fill="#134E4A">Verificador Fail-Closed</text>
  <text x="341" y="254" text-anchor="middle" font-size="9.5" fill="#115E59">Bounds + NaN/Inf guard</text>
  <text x="341" y="270" text-anchor="middle" font-size="9.5" fill="#115E59">Certificado Lean 4 opcional</text>

  <line x1="434" y1="252" x2="474" y2="252" stroke="#0F172A" stroke-width="2" marker-end="url(#arr3)"/>

  <rect x="478" y="212" width="185" height="80" rx="6" fill="#FEF3C7" stroke="#D97706"/>
  <text x="570" y="236" text-anchor="middle" font-size="11" font-weight="bold" fill="#92400E">Emisor Directo SSE2/AVX2</text>
  <text x="570" y="254" text-anchor="middle" font-size="9.5" fill="#78350F">mathesis2bin (sin CRT)</text>
  <text x="570" y="270" text-anchor="middle" font-size="9.5" fill="#78350F">Zero dependencias externas</text>

  <line x1="663" y1="252" x2="703" y2="252" stroke="#0F172A" stroke-width="2" marker-end="url(#arr3)"/>

  <rect x="707" y="212" width="173" height="80" rx="6" fill="#DCFCE7" stroke="#16A34A"/>
  <text x="793" y="236" text-anchor="middle" font-size="11" font-weight="bold" fill="#166534">Binario Nativo</text>
  <text x="793" y="254" text-anchor="middle" font-size="9.5" fill="#15803D">PE32+ (.exe) / ELF64</text>
  <text x="793" y="270" text-anchor="middle" font-size="9.5" fill="#15803D">Conexión directa PmtpShmBus</text>
</svg>'''

svgs["svg_cap5_scaling_latency_bars.svg"] = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 320" width="100%" font-family="Segoe UI, Arial, sans-serif">
  <rect x="0" y="0" width="920" height="320" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="460" y="28" text-anchor="middle" font-size="15" font-weight="bold" fill="#0F172A">Comparativa de Latencia Mediana en Silicio Clásico (D = 4096, Escala Logarítmica)</text>
  <text x="460" y="46" text-anchor="middle" font-size="11" fill="#475569">Mediciones reales en host AMD A4-6300 (Sección 5.3) — Menor es mejor</text>

  <line x1="210" y1="70" x2="210" y2="265" stroke="#334155" stroke-width="1.5"/>
  <line x1="210" y1="265" x2="870" y2="265" stroke="#334155" stroke-width="1.5"/>

  <line x1="375" y1="70" x2="375" y2="265" stroke="#E2E8F0" stroke-dasharray="4,3"/>
  <line x1="540" y1="70" x2="540" y2="265" stroke="#E2E8F0" stroke-dasharray="4,3"/>
  <line x1="705" y1="70" x2="705" y2="265" stroke="#E2E8F0" stroke-dasharray="4,3"/>
  <line x1="870" y1="70" x2="870" y2="265" stroke="#E2E8F0" stroke-dasharray="4,3"/>

  <text x="210" y="285" text-anchor="middle" font-size="10" fill="#475569">1 µs</text>
  <text x="375" y="285" text-anchor="middle" font-size="10" fill="#475569">10 µs</text>
  <text x="540" y="285" text-anchor="middle" font-size="10" fill="#475569">100 µs</text>
  <text x="705" y="285" text-anchor="middle" font-size="10" fill="#475569">1,000 µs (1 ms)</text>
  <text x="870" y="285" text-anchor="middle" font-size="10" fill="#475569">10,000 µs (10 ms)</text>

  <text x="200" y="96" text-anchor="end" font-size="11.5" font-weight="bold" fill="#0F766E">PMTP Inmutable (Zero-Copy)</text>
  <rect x="210" y="78" width="73" height="26" rx="4" fill="#0F766E"/>
  <text x="291" y="96" font-size="11" font-weight="bold" fill="#0F766E">2.77 µs (1,957× vs JSON)</text>

  <text x="200" y="134" text-anchor="end" font-size="11.5" font-weight="bold" fill="#0D9488">PMTP Seqlock + BLAKE2s</text>
  <rect x="210" y="116" width="101" height="26" rx="4" fill="#14B8A6"/>
  <text x="319" y="134" font-size="11" font-weight="bold" fill="#0D9488">~4.10 µs (Libre de tearing)</text>

  <text x="200" y="172" text-anchor="end" font-size="11.5" fill="#1E3A8A">C-Pickle (Binario local)</text>
  <rect x="210" y="154" width="189" height="26" rx="4" fill="#3B82F6"/>
  <text x="407" y="172" font-size="11" fill="#1E3A8A">13.9 µs (5× más lento)</text>

  <text x="200" y="210" text-anchor="end" font-size="11.5" fill="#B45309">TCP Loopback Socket</text>
  <rect x="210" y="192" width="572" height="26" rx="4" fill="#F59E0B"/>
  <text x="790" y="210" font-size="11" font-weight="bold" fill="#92400E">2,925 µs</text>

  <text x="200" y="248" text-anchor="end" font-size="11.5" font-weight="bold" fill="#991B1B">JSON / Texto 1D</text>
  <rect x="210" y="230" width="616" height="26" rx="4" fill="#DC2626"/>
  <text x="832" y="248" font-size="11" font-weight="bold" fill="#991B1B">5,421 µs</text>
</svg>'''

svgs["svg_cap6_nisq_heavy_hex_vs_einsof.svg"] = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 320" width="100%" font-family="Segoe UI, Arial, sans-serif">
  <defs>
    <marker id="arr4" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#1E293B"/>
    </marker>
  </defs>
  <rect x="0" y="0" width="920" height="320" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="460" y="28" text-anchor="middle" font-size="15" font-weight="bold" fill="#0F172A">Desacople Termodinámico (15 mK → 300 K) e Inversión Dual TREX + Pauli-Lindblad (Teorema 29)</text>

  <rect x="28" y="54" width="245" height="236" rx="8" fill="#EFF6FF" stroke="#2563EB" stroke-width="1.5"/>
  <text x="150" y="78" text-anchor="middle" font-size="12.5" font-weight="bold" fill="#1E3A8A">1. QPU Criogénica (15 mK)</text>
  <text x="150" y="96" text-anchor="middle" font-size="10.5" fill="#1E40AF">IBM Heron r2 (156 Qubits Heavy-Hex)</text>
  <rect x="46" y="112" width="209" height="58" rx="6" fill="#FFFFFF" stroke="#93C5FD"/>
  <text x="150" y="132" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#0F172A">Dodecaedro 20Q (Depth 298)</text>
  <text x="150" y="150" text-anchor="middle" font-size="10" fill="#991B1B">Fidelidad NISQ colapsa a ~5.0%</text>
  <rect x="46" y="182" width="209" height="90" rx="6" fill="#FFFFFF" stroke="#93C5FD"/>
  <text x="150" y="202" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#0F172A">Bitstrings Twirleados</text>
  <text x="150" y="220" text-anchor="middle" font-size="9.5" fill="#334155">Ruido térmico T1/T2 + SPAM</text>
  <text x="150" y="236" text-anchor="middle" font-size="9.5" fill="#334155">Expansión topológica ρ por SWAPs</text>
  <text x="150" y="254" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#1E40AF">Cross-verificado: Heron vs Eagle</text>

  <line x1="273" y1="172" x2="322" y2="172" stroke="#1E293B" stroke-width="2.2" marker-end="url(#arr4)"/>

  <rect x="326" y="54" width="270" height="236" rx="8" fill="#FEF3C7" stroke="#D97706" stroke-width="1.5"/>
  <text x="461" y="78" text-anchor="middle" font-size="12.5" font-weight="bold" fill="#92400E">2. Host Clásico (300 K)</text>
  <text x="461" y="96" text-anchor="middle" font-size="10.5" fill="#B45309">Inversión Determinista Dual Client-Side</text>
  <rect x="344" y="112" width="234" height="70" rx="6" fill="#FFFFFF" stroke="#FCD34D"/>
  <text x="461" y="132" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#0F172A">SPAM TREX + Pauli-Lindblad</text>
  <text x="461" y="150" text-anchor="middle" font-size="10" fill="#78350F">γ_TREX = 1.0482 | γ_Lindblad = 1.0606</text>
  <text x="461" y="166" text-anchor="middle" font-size="10" font-weight="bold" fill="#92400E">γ_dual = 1.1117</text>

  <rect x="344" y="194" width="234" height="78" rx="6" fill="#FFFFFF" stroke="#FCD34D"/>
  <text x="461" y="214" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#0F172A">Proyección Continua Stiefel</text>
  <text x="461" y="232" text-anchor="middle" font-size="10" fill="#0F766E">Retracción Polar Orden 4</text>
  <text x="461" y="250" text-anchor="middle" font-size="10" fill="#334155">||WᵀW - I_k||_F ≤ 4.93×10⁻¹⁶</text>

  <line x1="596" y1="172" x2="645" y2="172" stroke="#1E293B" stroke-width="2.2" marker-end="url(#arr4)"/>

  <rect x="649" y="54" width="243" height="236" rx="8" fill="#F0FDFA" stroke="#0F766E" stroke-width="1.5"/>
  <text x="770" y="78" text-anchor="middle" font-size="12.5" font-weight="bold" fill="#134E4A">3. Certificación Teorema 29</text>
  <rect x="667" y="102" width="207" height="72" rx="6" fill="#FFFFFF" stroke="#5EEAD4"/>
  <text x="770" y="124" text-anchor="middle" font-size="11" font-weight="bold" fill="#0F766E">Fidelidad Latente EinsofOS</text>
  <text x="770" y="144" text-anchor="middle" font-size="12" font-weight="bold" fill="#134E4A">0.9999999999999996</text>
  <text x="770" y="162" text-anchor="middle" font-size="9.5" fill="#334155">vs. ~0.050 en NISQ Depth 298</text>

  <rect x="667" y="188" width="207" height="84" rx="6" fill="#CCFBF1" stroke="#0D9488"/>
  <text x="770" y="214" text-anchor="middle" font-size="12" font-weight="bold" fill="#134E4A">Ratio de Superioridad</text>
  <text x="770" y="242" text-anchor="middle" font-size="20" font-weight="bold" fill="#0F766E">19.985×</text>
  <text x="770" y="262" text-anchor="middle" font-size="9.5" fill="#115E59">Tri-Hardware Cross-Verified (Exit 0)</text>
</svg>'''

svgs["svg_cap7_redteam_gates_architecture.svg"] = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 310" width="100%" font-family="Segoe UI, Arial, sans-serif">
  <defs>
    <marker id="arr5" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F172A"/>
    </marker>
  </defs>
  <rect x="0" y="0" width="920" height="310" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="460" y="28" text-anchor="middle" font-size="15" font-weight="bold" fill="#0F172A">Compuerta de Admisibilidad en 3 Niveles (Teoremas 34–37) y Auditoría Simétrica Fail-Closed</text>

  <rect x="28" y="56" width="185" height="170" rx="8" fill="#EFF6FF" stroke="#2563EB" stroke-width="1.5"/>
  <text x="120" y="82" text-anchor="middle" font-size="12" font-weight="bold" fill="#1E3A8A">Gate 1: Sintaxis / Finitud</text>
  <text x="120" y="106" text-anchor="middle" font-size="10.5" fill="#334155">Validación .mth / DuckVM</text>
  <text x="120" y="126" text-anchor="middle" font-size="10" fill="#991B1B">Rechaza NaN / Inf / bool</text>
  <text x="120" y="144" text-anchor="middle" font-size="10" fill="#991B1B">|n| &gt; 2⁵³ o ragged depth</text>
  <text x="120" y="176" text-anchor="middle" font-size="10" font-weight="bold" fill="#1E40AF">PASS → Gate 2</text>
  <text x="120" y="196" text-anchor="middle" font-size="10" font-weight="bold" fill="#991B1B">FAIL → Rechazo inmediato</text>

  <line x1="213" y1="141" x2="253" y2="141" stroke="#0F172A" stroke-width="2" marker-end="url(#arr5)"/>

  <rect x="257" y="56" width="195" height="170" rx="8" fill="#CCFBF1" stroke="#0F766E" stroke-width="1.5"/>
  <text x="354" y="82" text-anchor="middle" font-size="12" font-weight="bold" fill="#134E4A">Gate 2: Geometría St(k,D)</text>
  <text x="354" y="106" text-anchor="middle" font-size="10.5" fill="#115E59">Isometría en Variedad</text>
  <text x="354" y="126" text-anchor="middle" font-size="10" fill="#0F766E">||WᵀW - I_k||_F ≤ 10⁻¹²</text>
  <text x="354" y="144" text-anchor="middle" font-size="10" fill="#115E59">Suma exacta math.fsum</text>
  <text x="354" y="176" text-anchor="middle" font-size="10" font-weight="bold" fill="#0F766E">PASS → Gate 3</text>
  <text x="354" y="196" text-anchor="middle" font-size="10" font-weight="bold" fill="#991B1B">FAIL → Retracción / Veto</text>

  <line x1="452" y1="141" x2="492" y2="141" stroke="#0F172A" stroke-width="2" marker-end="url(#arr5)"/>

  <rect x="496" y="56" width="200" height="170" rx="8" fill="#FEF3C7" stroke="#D97706" stroke-width="1.5"/>
  <text x="596" y="82" text-anchor="middle" font-size="12" font-weight="bold" fill="#92400E">Gate 3: Cociente Gr(k,D)</text>
  <text x="596" y="106" text-anchor="middle" font-size="10.5" fill="#78350F">Alineamiento Semántico</text>
  <text x="596" y="126" text-anchor="middle" font-size="10" fill="#78350F">Resuelve ambigüedad O(k)</text>
  <text x="596" y="144" text-anchor="middle" font-size="10" fill="#92400E">Detector Polar vs QR (24/24)</text>
  <text x="596" y="176" text-anchor="middle" font-size="10" font-weight="bold" fill="#92400E">PASS → EvidenceLedger</text>
  <text x="596" y="196" text-anchor="middle" font-size="10" font-weight="bold" fill="#991B1B">FAIL → Fallback seguro</text>

  <line x1="696" y1="141" x2="736" y2="141" stroke="#0F172A" stroke-width="2" marker-end="url(#arr5)"/>

  <rect x="740" y="56" width="154" height="170" rx="8" fill="#DCFCE7" stroke="#16A34A" stroke-width="1.5"/>
  <text x="817" y="82" text-anchor="middle" font-size="12" font-weight="bold" fill="#166534">TALOS-ISA v2</text>
  <text x="817" y="106" text-anchor="middle" font-size="10" fill="#15803D">EvidenceLedger</text>
  <text x="817" y="126" text-anchor="middle" font-size="10" fill="#15803D">Anti-fabricación</text>
  <text x="817" y="144" text-anchor="middle" font-size="10" fill="#15803D">100% determinista</text>
  <text x="817" y="176" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#166534">Exit Code 0</text>
  <text x="817" y="196" text-anchor="middle" font-size="9.5" fill="#166534">Certificado PG16</text>

  <rect x="28" y="244" width="866" height="46" rx="6" fill="#F1F5F9" stroke="#94A3B8"/>
  <text x="461" y="264" text-anchor="middle" font-size="11" font-weight="bold" fill="#0F172A">Principio de Honestidad Simétrica: Gate 1 + Gate 2 (sintaxis + geometría) ≠ Gate 3 (semántica)</text>
  <text x="461" y="280" text-anchor="middle" font-size="10" fill="#475569">Toda vulnerabilidad detectada (REM-01 a REM-32) y límite empírico negativo se documenta explícitamente sin ocultamiento.</text>
</svg>'''

for name, content in svgs.items():
    (OUT / "svg" / name).write_text(content, encoding="utf-8")
print(f"Generated {len(svgs)} custom vector SVGs in {OUT / 'svg'}")
