# Auditoría Externa de Reproducción Independiente (Kaggle Tesla T4 — Rondas 1–10c)

**Auditor Independiente:** Rafael Loré (`@rafalore`)  
**Fecha:** 2 de diciembre de 2026  
**Entorno:** Kaggle GPU Tesla T4 (14.6–15 GB VRAM), CPU Kaggle (Ronda X2), semilla fija `20261130`, decodificación greedy (`do_sample=False`), IC95 por bootstrap/Wilson.  
**Política de Certificación Simétrica (Regla 1):** Reportamos con el mismo rigor empírico lo confirmado en silicio y lo no reproducido o pendiente de corrección.

---

## 1. Hallazgos Confirmados Empíricamente
1. **Memoria Compartida Intra-Modelo (KV-Cache):** Misma exactitud con **`-76%` a `-81%` menos tokens** en el receptor y **`-55%` menos latencia** (Rondas 4, 9b y 10; `10/10` con `14.5` vs `61.4` tokens en Ronda 9b).
2. **Token Disparador Entrenado (`<|mathesis|>` en `fp32`):** Exactitud sube de **`16.7%`** (sin token) a **`46.7%`** (con token entrenado en `fp32`), logrando **`96.7%`** de formato válido frente a `0%` sin entrenar (Ronda 10b3).
3. **Runtime Nativo MATHESIS (Ronda X2):** Precisión numérica equivalente a C (`||Q^T Q - I||_F ~ 1e-15`), **arranque en frío más rápido de todos los runtimes evaluados (`0.31 ms`)** y cero dependencias externas.

## 2. Hallazgos No Reproducidos / Frentes Abiertos de Ingeniería
1. **Comunicación Latente entre Modelos Distintos (Ronda 10c — 60 GSM8K):** C2C con fuser oficial (`qwen3_0.6b+qwen2.5_1.5b_math_Fuser`) obtuvo **`36.7%`** `[25.0–48.3]` frente a **`55.0%`** `[41.7–66.7]` del receptor solo y **`78.3%`** `[68.3–88.3]` de comunicación por texto (diferencia pareada `-41.7` pts, IC95 `[-56.7, -25.0]`). *Acción:* entrenar fuser sobre el formato propio y reportar siempre la línea base de texto pareada.
2. **Stiefel-LoRA / OFT en Ajuste Fino (Rondas 10 y 10b3):** Con presupuesto de 200 pasos, LoRA-Stiefel obtuvo `12%` `[6–19]` (vs `13%` base y `24%` `[16–32]` QLoRA) y OFT `2%`. *Acción:* evaluar con mayor presupuesto (`>= 1000` pasos), optimizador riemanniano y barrido de tasa de aprendizaje.
3. **Tokens Disparadores Sin Entrenar y Precisión `fp16` (Rondas 9, 9b, 10):** Un token nuevo sin entrenar no altera la exactitud (`10/12` con y sin), y entrenar el embedding en `fp16` divergió (`0%`). *Acción:* el entrenamiento del trigger token en **`fp32`** pasa a ser paso obligatorio.
4. **Higiene de Arnés y Reproducibilidad (Rondas 5, 6, 8–10b5):** Todo harness LLM debe cargar pesos reales (`from_pretrained`), registrar `sha256` + commit exacto + versiones fijadas con `==`, aislar stacks conflictivos con `uv` en `/kaggle/tmp`, emitir `predictions.jsonl` por ítem, y reportar por separado latencia **in-process** (`5.2 us` lote `64x4` en MATHESIS vs `1.97 us` MGS2 en C) y **cold-start** (`0.31 ms`).
5. **Hoja de Ruta MATHESIS (Ronda X2):** Incorporar instrucción de bucle, lectura de entrada por `stdin`/archivo y verificación por lote (para evitar desenrollado que falla en ELFs > `2900` retracciones).

---

## 2.1 Extensión Kaggle T4 v2 (`n=200` / brazo, `fp32`, `peft 0.21.2`) y Remediación Lipschitz / CoT RiemannLoRA (6 dic 2026)
- **Ablación `2x2` (`n=200` por brazo, `apply_chat_template`, `max_new_tokens=192`):** `base = 70.0%`, `trigger_only (<|mathesis|>) = 74.0%` (`+4.0 pts`), `sham_token_ctrl = 64.0%` (`+10.0 pts` ventaja específica de `<|mathesis|>`).
- **Límite Empírico Negativo (Colapso por Cortocircuito sin CoT):** Entrenar `LoRA` sobre `#### <gold>` sin traza CoT degradó a `4.0%` (`lora_fp32_only`) y `2.5%` (`mathesis_plus_lora_fp32`, `32.59 ms` vs `398.67 ms` base) al suprimir la cadena paso a paso. *Remediación implementada:* máscara de prompt (`labels=-100`) sobre trazas CoT completas + `RiemannLoRA` en `fp32` (`train_riemann_lora_fp32` en `benchmarks/fp32_mathesis_ablation_200.py`) con proyección tangente $\Pi_{T_Q}(G)$, retracción Cayley/QR en `fp64` sobre `lora_A.T` $\in \mathrm{St}(D_{\text{in}}, r)$ y `weight_decay = 0` sobre $Q$.
- **Cota Espectral de Lipschitz para Mezcla Residual $\alpha$ (`attach_stiefel_layer_hook`):** En el barrido de $\alpha$ (`stiefel_defect = 2.698e-14`), $\alpha=0.05$ sostuvo paridad (`70.5%`, drift `0.002215`), mientras $\alpha=0.15$ cayó a `54.5%` (drift `0.002539`) frente a control aleatorio `38.5%` (drift `0.023319`, `9.2x` menor deriva). Para acotar formalmente la perturbación residual $\|(1-\alpha)h + \alpha(hW) - h\|_2 \le \alpha \|W - I\|_2 \|h\|_2 \le \delta_{\max}\|h\|_2$, se implementó `compute_stiefel_lipschitz_bound` ($\alpha_{\max} = \delta_{\max} / \|W - I\|_2$) con recorte automático por defecto (`enforce_lipschitz=True`, $\delta_{\max}=0.05$).

---

## 3. Figuras Científicas Verificadas (`docs/figures/`, por Priyansh Pareshkumar / `@Athleity`)
Auditadas 1:1 contra nuestros JSON de silicio y telemetría IBM Heron r2 (`ibm_fez`, job `dc48c3inj2vs73djlu60`):
- `docs/figures/graph_01_lollipop.png` — Comparativa ROC-AUC Classical ML vs. Quantum-Kernel (`1-WL: 0.6059`, `RBF SVM: 0.6007`, `RF: 0.4514`, `Noisy QSVM: 1.0000`, `POLYDIM: 1.0000`).
- `docs/figures/graph_02_barren_plateau.png` (`.pdf`, `.svg`) — Escalamiento de varianza `4Q -> 12Q` (`HEA 313x`, `Ambient 468x`, `POLYDIM 0.419x`).
- `docs/figures/graph_03_stiefel_isometry.png` (`.pdf`, `.svg`) — Preservación numérica de isometría Stiefel (`9.1130e-16` a `9.9157e-16`, `4.10–4.47x` float64 epsilon).
- `docs/figures/graph_04_ibm_gram_matrices.png` & `graph_04_ibm_gram_lines.png` (`.pdf`, `.svg`) — Validación experimental de matriz de Gram `4x4` en `ibm_fez` (raw vs. referencia procesada Lindblad-TREX + PSD y residuales con signo).
