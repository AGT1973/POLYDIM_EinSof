# 📊 POLYDIM-PMTP BENCHMARK SUITE (BENCHMARKS.md)
## Mediciones Empíricas Locales & Desglose de Alcance (`CLAIMS.md`)

> **Política de Honestidad Radical (Regla 1 & P-01..P-30):** Ningún benchmark compara inferencia LLM con un puntero de memoria compartida ni reporta throughput nominal por encima de la DRAM física (`229.88 GB/s` retirado — era goodput de caché L2/L3 en microbenchmark C++/Rust, ver `tests/test_cross_cpp_rust.py`). Todo payload `float64` serializado a JSON es bit-a-bit idéntico (`roundtrip = 0 bits perdidos`); la ventaja de SHM es **menor overhead de formato/CPU/copia y autenticación**, no fidelidad aritmética frente a JSON.

---

### 0. Benchmark IPC Neutral Multi-Proceso SO & Ablación Stiefel (`D = 1024..16384`, P50 / P95 / P99)
**Script Reproducible:** [`benchmarks/benchmark_ipc_neutral.py`](benchmarks/benchmark_ipc_neutral.py)  
**Datos Crudos:** [`benchmarks/benchmark_ipc_neutral_results.json`](benchmarks/benchmark_ipc_neutral_results.json) | [`benchmarks/benchmark_ipc_neutral_results.csv`](benchmarks/benchmark_ipc_neutral_results.csv)  
**Separación Metodológica:** `pmtp_shm_cross_process_os_ipc_mac` mide **IPC real entre dos procesos independientes del SO** (`parent_pid != child_pid`, sincronización por Pipe + cabecera ABI 64B `AtelierSlabHeader` + lectura TOCTOU-safe *zero-serialization private snapshot* + `SipHash-2-4` MAC64). Las filas `*intraprocess*` se reportan por separado exclusivamente como referencia de memoria dentro de un mismo PID.

| $D$ (`bytes`) | Método | `p50` (µs) | `p95` (µs) | `p99` (µs) | Throughput efectivo R+W (GB/s) | Relación vs JSON TCP (`p50`) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `1024` (`8,192 B`) | `json_tcp_loopback` *(loopback TCP)* | 2,556.85 | 3,076.63 | 4,702.92 | 0.0064 | 1.0× |
| `1024` (`8,192 B`) | `pickle_bytes_intraprocess` *(ref. intra-proceso 1 PID)* | 44.20 | 124.25 | 454.39 | 0.3707 | 57.8× |
| `1024` (`8,192 B`) | `raw_shm_intraprocess_memcpy` *(ref. intra-proceso 1 PID)* | 5.60 | 5.90 | 6.00 | 2.9257 | 456.6× |
| `1024` (`8,192 B`) | `pmtp_shm_intraprocess_seqlock_nomac` *(ref. intra-proceso 1 PID)* | 231.05 | 308.91 | 669.00 | 0.0709 | 11.1× |
| `1024` (`8,192 B`) | `pmtp_shm_intraprocess_mac_seqlock` *(ref. intra-proceso 1 PID)* | 330.95 | 477.45 | 4,312.64 | 0.0495 | 7.7× |
| `1024` (`8,192 B`) | **`pmtp_shm_cross_process_os_ipc_mac`** *(IPC real 2 PIDs)* | **278.30** | 406.68 | 584.55 | 0.0589 | **9.2×** |
| `4096` (`32,768 B`) | `json_tcp_loopback` *(loopback TCP)* | 9,535.70 | 18,645.64 | 60,337.96 | 0.0069 | 1.0× |
| `4096` (`32,768 B`) | `pickle_bytes_intraprocess` *(ref. intra-proceso 1 PID)* | 63.20 | 69.23 | 98.03 | 1.0370 | 150.9× |
| `4096` (`32,768 B`) | `raw_shm_intraprocess_memcpy` *(ref. intra-proceso 1 PID)* | 15.00 | 36.43 | 49.13 | 4.3691 | 635.7× |
| `4096` (`32,768 B`) | `pmtp_shm_intraprocess_seqlock_nomac` *(ref. intra-proceso 1 PID)* | 257.25 | 513.66 | 1,049.54 | 0.2548 | 37.1× |
| `4096` (`32,768 B`) | `pmtp_shm_intraprocess_mac_seqlock` *(ref. intra-proceso 1 PID)* | 272.85 | 356.42 | 700.77 | 0.2402 | 34.9× |
| `4096` (`32,768 B`) | **`pmtp_shm_cross_process_os_ipc_mac`** *(IPC real 2 PIDs)* | **509.05** | 830.56 | 2,406.82 | 0.1287 | **18.7×** |
| `16384` (`131,072 B`) | `json_tcp_loopback` *(loopback TCP)* | 35,898.35 | 148,549.02 | 320,644.09 | 0.0073 | 1.0× |
| `16384` (`131,072 B`) | `pickle_bytes_intraprocess` *(ref. intra-proceso 1 PID)* | 120.45 | 150.34 | 259.70 | 2.1764 | 298.0× |
| `16384` (`131,072 B`) | `raw_shm_intraprocess_memcpy` *(ref. intra-proceso 1 PID)* | 47.00 | 56.83 | 73.36 | 5.5775 | 763.8× |
| `16384` (`131,072 B`) | `pmtp_shm_intraprocess_seqlock_nomac` *(ref. intra-proceso 1 PID)* | 496.50 | 866.87 | 1,357.55 | 0.5280 | 72.3× |
| `16384` (`131,072 B`) | `pmtp_shm_intraprocess_mac_seqlock` *(ref. intra-proceso 1 PID)* | 634.30 | 879.10 | 1,217.17 | 0.4133 | 56.6× |
| `16384` (`131,072 B`) | **`pmtp_shm_cross_process_os_ipc_mac`** *(IPC real 2 PIDs)* | **1,020.25** | 1,370.51 | 1,592.12 | 0.2569 | **35.2×** |

### 1. Experimento Histórico de Inyección Latente (`run_six_decisive_proofs`) — Resultado Mixto
**Nota de Acotamiento:** Este piloto temprano (`n=20` muestras) comparó prompts REST completos (`350-1200 ms`, inferencia de lenguaje + red) contra transporte SHM local.
- **Exactitud Semántica:** El brazo texto obtuvo **80.0%** (`16/20`) y el brazo PMTP obtuvo **75.0%** (`15/20`, **5 puntos porcentuales inferior al texto plano**; no debe presentarse como paridad ni comparar contra `20%` aleatorio).
- **Latencia de Transporte vs End-to-End:** La lectura de puntero local (`3.8 us`) excluye la extracción/proyección en el modelo; ver Tabla 0 para el costo desglosado neutro.

---

### 2. Multi-Hop Reasoning Chains (Amdahl's Law Multiplier)
**Report**: `EXTERNAL_BENCHMARK_REPORT` (5-step chained agent reasoning).

| Stage | Baseline Text Token Count | PMTP Token Count | Token Reduction % |
| :--- | :--- | :--- | :--- |
| **Hop 1 (Ingest & Plan)** | 480 tokens | 480 tokens | 0% (Initial input) |
| **Hop 2 (Analysis)** | 1,240 tokens | 510 tokens | 58.8% |
| **Hop 3 (Refinement)** | 2,450 tokens | 535 tokens | 78.1% |
| **Hop 4 (Verification)** | 3,890 tokens | 550 tokens | 85.8% |
| **Hop 5 (Final Answer)** | 5,120 tokens | 567 tokens | **88.9% - 93.2%** |

**Amdahl Acceleration Factor**:
$$S = \frac{1}{1 - 0.80} = 5.0\times \quad \text{up to} \quad S = \frac{1}{1 - 0.90} = 10.0\times$$

---

### 3. Local Physical Hardware Audit (Rule 19 Certification)
**Script**: `tests/test_pmtp_silicon.py` (AVX2 + FP64 + Qwen2.5 on host silicon)
- **T-MP15 / T-MP17 / T-MP20**: Atomic concurrency, monitor and leases: **PASS**
- **T-MP18**: PolarSafe V2 scale-invariance:
  $$\|\mathbf{W}^T \mathbf{W} - \mathbf{I}\|_\infty = \mathbf{1.11 \times 10^{-15}} \quad (\text{Newton-Schulz Order 5})$$
- **T-MP21**: Sequence-to-Core ABI and anti-aliasing immutability: **PASS**
- **T-MP22**: Neural interoperability with KV-Cache:
  $$\text{max\_abs\_logit\_diff} = \mathbf{0.0} \quad (\text{Tokens match bit-by-bit})$$
- **Latency & Exit Code**: 61.19s total audit | **EXIT CODE 0**.

---

### 5. HumanEval+ Pilot-20 Exploratorio (`n=20`, sin significancia estadística general) & Ablación 164 Ensayos (QDWH)
**Piloto Exploratorio Cerebras CS-3 (`n=20` tareas, diferencia de 3 tareas entre 13/20 y 16/20 — muestra insuficiente para inferir ventaja estadística general):** [`benchmarks/run_pilot20_humanevalplus_abcd.py`](benchmarks/run_pilot20_humanevalplus_abcd.py)  
**JSON Crudo Pilot-20:** [`benchmarks/PILOT20_HUMANEVALPLUS_REPORT_A_B_C_D.json`](benchmarks/PILOT20_HUMANEVALPLUS_REPORT_A_B_C_D.json)  
**Ablación 164 Ensayos en Vivo (QDWH + SHM/memfd 0600/MAC):** [`benchmarks/humaneval_plus_ablation_164_real.py`](benchmarks/humaneval_plus_ablation_164_real.py) | [`benchmarks/humaneval_plus_ablation_164_real.json`](benchmarks/humaneval_plus_ablation_164_real.json)

| Métrica Medida (Real) | Brazo A: Relevo Texto 1D | Brazo B: Vector Afín (Sin Stiefel) | Brazo C: POLYDIM QDWH + PMTP | Brazo D: Zero-Hop Directo |
| :--- | :---: | :---: | :---: | :---: |
| **HumanEval Base Pass@1 (20 tareas)** | 65.0% (13/20) | 70.0% (14/20) | **80.0% (16/20)** | **90.0% (18/20)** |
| **HumanEval+ Adversarial Pass@1** | 60.0% (12/20) | 70.0% (14/20) | **75.0% (15/20)** | **85.0% (17/20)** |
| **Tokens Totales Facturados (20 tareas)** | 65,903 tokens | 16,868 tokens | 17,382 tokens | **14,910 tokens** |
| **Defecto Ortogonal 10 Saltos (164 ensayos)**| N/A (1D string) | $8.27 \times 10^{3}$ *(Colapso)* | **$8.88 \times 10^{-16}$** (Máx $1.33 \times 10^{-15}$, `164/164` QDWH) | N/A (Raw SHM) |
| **Latencia Desglosada (`T_proj` / `T_ipc` / `T_e2e`)** | 2.4255 ms (JSON roundtrip) | 930.55 μs | $T_{\text{proj}}=8.89$ ms + $T_{\text{ipc}}=354.4$ μs = $9.26$ ms | **256.2 μs** (p95: 289.9 μs) |
| **Exit Code** | 0 | 0 | **0 (164/164 QDWH + MAC OK)** | **0 (164/164 MAC OK)** |

---

### 6. Matriz Dimensional End-to-End en Silicio: JSON 1D vs. PMTP ($T_{\text{proj}} + T_{\text{sync}} + T_{\text{copy}}$)
**Script Reproducible:** [`benchmarks/benchmark_matriz_con_vs_sin_pmtp.py`](benchmarks/benchmark_matriz_con_vs_sin_pmtp.py)  
**JSON Crudo:** [`benchmarks/benchmark_matriz_con_vs_sin_pmtp.json`](benchmarks/benchmark_matriz_con_vs_sin_pmtp.json)

| Dimensión Latente | Baseline JSON 1D (Local) | $T_{\text{proj}}$ (QDWH Frío) | $T_{\text{sync}}$ (Seqlock+MAC) | $T_{\text{copy}}$ (SHM) | $T_{\text{ipc}}$ ($T_{\text{sync}}+T_{\text{copy}}$) | $T_{\text{e2e}}$ (Total Frío) | Speedup IPC / E2E | Defecto Stiefel |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **$D = 2048$ (`St(16,2048)`)** | 3.62 ms (45,736 B) | 16.95 ms | 163.1 μs | 81.7 μs | **244.8 μs** | 17.20 ms | **14.8× IPC** / 0.21× E2E | **$6.66 \times 10^{-16}$** |
| **$D = 4096$ (`St(16,4096)`)** | 7.36 ms (92,031 B) | 39.18 ms | 284.1 μs | 107.4 μs | **391.5 μs** | 39.58 ms | **18.8× IPC** / 0.19× E2E | **$6.66 \times 10^{-16}$** |
| **$D = 5120$ (`St(16,5120)`)** | 9.36 ms (115,226 B) | 48.00 ms | 351.2 μs | 141.9 μs | **493.1 μs** | 48.54 ms | **19.0× IPC** / 0.19× E2E | **$6.66 \times 10^{-16}$** |
| **$D = 8192$ (`St(16,8192)`)** | 14.83 ms (185,103 B) | 122.79 ms | 583.2 μs | 208.8 μs | **792.0 μs** | 123.58 ms | **18.7× IPC** / 0.12× E2E | **$4.44 \times 10^{-16}$** |

> Auditoría en 1 comando vía Docker (incluye ASan/UBSan + `memfd_create` + `0600` + `pytest` + benchmarks):
> ```bash
> docker build -t polydim-audit . && docker run --rm --ipc=private polydim-audit
> ```

---

### 7. Transpilador Nativo PE64 SSE2 (mathesis2bin) vs. C++20 MSVC (AMD A4-6300 Silicio Físico)
**Test Suite**: `mathesis/tests/test_compare_cpp_vs_mathesis2bin.py` (8/8 PASS)  
**Arquitectura**: Emisión directa Espacio Vectorial $\to$ Opcodes x86_64 SSE2 sin CRT ni ensamblador intermedio.

| Métrica Medida (AMD A4-6300 SSE2) | Camino Humano (C++20 MSVC /O2 /arch:AVX) | Camino Directo (mathesis2bin PE64 SSE2) | Ratio / Mejora |
| :--- | :---: | :---: | :---: |
| **Tamaño Binario Ejecutable** | 1,009,664 bytes (1,010 KB) | **2,048 bytes** (2.0 KB) | **493× más compacto** |
| **Secciones del PE** | .text, .rdata, .data, .pdata, .reloc | **1 sola sección unificada (.text)** | Zero headers bloated |
| **Latencia p50 (Retracción Stiefel)** | 21.87 ms | **9.20 ms** | **2.38× más veloz** |
| **Defecto Isometría $\|\mathbf{W}^T \mathbf{W} - \mathbf{I}\|_\infty$** | $2.22 \times 10^{-16}$ | **$8.88 \times 10^{-16}$** | Cota máquina IEEE-754 ($< 10^{-15}$) |
| **Dependencia de CRT / DLLs** | KERNEL32.dll, MSVCP140.dll, VCRUNTIME140.dll | **100% Autónomo (Zero CRT / Zero DLL)** | Soberanía absoluta de silicio |
| **Salida Ghost Protocol** | Formato de consola tradicional | **Tupla Silicio (ExitCode, Latency, NormErr, Checks)** | Protocolo Fantasma Nativo |
| **Exit Code** | 0 | **0 (8/8 PASS)** | Verificación física certificada |

---

### 8. Universal Procrustes Anchor Handshake (`< 50 ms`, Visión 2030 Co-Working AI)
**Script Reproducible:** [`benchmarks/benchmark_procrustes_anchor_handshake.py`](benchmarks/benchmark_procrustes_anchor_handshake.py)  
**JSON Crudo:** [`benchmarks/benchmark_procrustes_anchor_handshake.json`](benchmarks/benchmark_procrustes_anchor_handshake.json)  
**Tests Formales:** [`tests/test_procrustes_anchor_handshake.py`](tests/test_procrustes_anchor_handshake.py) (`7/7 PASS`)  
**Hardware Medido:** AMD64 Family 21 Model 19 Stepping 1 (Host Windows 11, Python 3.15.0, NumPy `2.5.4`)

| Modelo Simulado | $(N_{\text{anclas}}, D, k)$ | Fast Spectral Polar (min / med) | Full SVD (`align_spaces`) | QDWH (`polar_safe_v2`) | Defecto $\|\mathbf{W}^T\mathbf{W}-\mathbf{I}_k\|_F / \sqrt{k}$ | $< 50\,\text{ms}$ (med) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Einsof-ALADIN-Local** | $(64, 1536, 64)$ | **13.96 / 14.55 ms** | 24.37 ms | 107.22 ms | **$2.371 \times 10^{-16}$** | **YES** |
| **Qwen3-1.5B** | $(64, 2048, 64)$ | **20.35 / 23.04 ms** | 42.51 ms | 208.32 ms | **$2.411 \times 10^{-16}$** | **YES** |
| **Kimi-K3.1-Pro** | $(64, 4096, 64)$ | **35.88 / 37.54 ms** | 89.33 ms | 374.91 ms | **$2.385 \times 10^{-16}$** | **YES** |
| **DeepSeek-V4** | $(64, 5120, 64)$ | **43.08 / 45.18 ms** | 120.95 ms | 468.51 ms | **$2.156 \times 10^{-16}$** | **YES** |
| **Kimi-K3.1-Pro (128A)** | $(128, 4096, 64)$ | **48.45 / 52.46 ms** | 121.52 ms | 441.13 ms | **$2.092 \times 10^{-16}$** | ~50 ms (min $<50$) |
| **LLaMA-4-70B** | $(64, 8192, 64)$ | **93.36 / 116.02 ms** | 312.18 ms | 1982.57 ms | **$2.632 \times 10^{-16}$** | 17.1× vs QDWH |

- **Alineamiento Inter-Modelos (10 pares heterogéneos):** `noiseless_isometric` $\cos_{\min} = 1.000000000000$; ruido relativo $10\%$ $\cos_{\min} = 0.994740$ ($\cos_{\text{mean}} = 0.994897$).
- **Cadena de 50 Saltos Heterogéneos:** Stiefel Procrustes preserva $\|\mathbf{h}_{50}\|_2 = 0.999999999999997$ (deriva $2.89 \times 10^{-15}$, $\cos = 1.000000000000000$); operador lineal sin restricción colapsa a $\|\mathbf{h}_{50}\|_2 = 1.210 \times 10^{-14}$.
- **Integración Zero-Copy `PmtpShmBus` + DLPack RO + `SipHash-2-4`:** IPC `978.5 us`, error de reconstrucción máx. $1.09 \times 10^{-16}$, `modifies_ai_model_weights = false` (`1.0` de similitud coseno en SHM es tautológica por tratarse del mismo segmento en memoria; el control plane consume descriptores de ~4–9 tokens cuando cruza chat LLM).

---

### 9. Compuerta de Admisibilidad en 3 Niveles, Límites Negativos (Rondas 1–10c) y Descubribilidad AI
- **Índice Maestro Máquina-Legible:** [`AI_DISCOVERY_BENCHMARK_INDEX.json`](AI_DISCOVERY_BENCHMARK_INDEX.json)
- **Implementación & Tests:** [`pmtp/pmtp_admissibility.py`](pmtp/pmtp_admissibility.py) y [`tests/test_admissibility_gate.py`](tests/test_admissibility_gate.py) (verifica contraejemplos de rotación $\mathrm{St}(1,2)$ y ambigüedad de gauge $U \mapsto UQ \in O(k)$ en $\mathrm{Gr}(k,D) = \mathrm{St}(k,D)/O(k)$).
- **Auditoría Simétrica Kaggle T4 (`docs/AUDITORIA_REPRODUCCION_KAGGLE_T4_RONDAS_1_10C.md`):**
  - *Positivos verificados:* KV-SHM mismo modelo (`-76%` a `-81%` tokens, `-55%` latencia); trigger `<|mathesis|>` en `fp32` (`16.7% → 46.7%`, `96.7%` formato válido); `mthc.py` (`~1e-15` defecto, `0.31 ms` cold start).
  - *Negativos verificados:* hooks Stiefel sin entrenar (`83%` vs `83%`); C2C `bf16` cross-model sin alinear (`36.7%` vs `55.0%` receptor solo vs `78.3%` texto, `-41.7` pts, `IC95 [-56.7, -25.0]`); Stiefel LoRA ingenuo sin escala Frobenius (`12%`/`2%` vs `24%` QLoRA).
- **Puente Estándar Zero-Custom-Loader (`16 harnesses`, `trust_remote_code=False`):** [`standard_harness/README.md`](standard_harness/README.md) (`python -m standard_harness.polydim_standard_cli doctor`).

---

### 10. Taxonomía de Transporte SHM, Proyección Subespacial ($k < D$) y Paridad ABI 64B Cross-Compilada
- **Separación explícita de modos de transporte:**
  1. `zero-copy (DLPack v1+, lifetime=lease)`: expone cápsula read-only directa sobre la página SHM reteniendo el lease mientras viva el consumidor (`PmtpShmBus.get_zero_copy_dlpack_tensor`).
  2. `snapshot-private (copy, TOCTOU-safe)`: copia defensiva verificada bajo seqlock + `SipHash-2-4` MAC64 (`read_snapshot_private_verified`), aislando al lector frente a escrituras concurrentes.
  3. `JSON (1D roundtrip)`: representación serializada de referencia sin pérdida aritmética FP64, pero con mayor costo de formato, copia y tokens.
- **Límite de isometría para subespacios $k < D$:** la propiedad $\|\mathbf{W}^\top \mathbf{W} - \mathbf{I}_k\|_F \le \varepsilon$ certifica isometría **solo sobre el subespacio imagen $\operatorname{Im}(\mathbf{W})$ de dimensión $k$**. Al proyectar $\mathbf{X} \in \mathbb{R}^{D \times N}$ desde $\mathbb{R}^D$ hacia $\mathrm{St}(k, D)$, la componente ortogonal descartada se cuantifica como:
  $$\text{reconstruction\_error} = \frac{\|(\mathbf{I}_D - \mathbf{W}\mathbf{W}^\top)\mathbf{X}\|_F}{\|\mathbf{X}\|_F}$$
- **Verificación ABI 64B Cross-Compilada:** [`tools/header_abi_probe.py`](tools/header_abi_probe.py) verifica `sizeof == 64`, `alignof == 64` y `offsetof` campo por campo entre Python `ctypes`, Rust (`tools/header_abi_probe.rs`, `rustc`) y C11 (`tools/header_abi_probe.c`).


