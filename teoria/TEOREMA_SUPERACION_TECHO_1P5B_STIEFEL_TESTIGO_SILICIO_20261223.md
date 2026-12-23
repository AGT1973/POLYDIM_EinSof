# Teoría y Verificación en Silicio: Superación Arquitectónica del Techo `1.5B` en CPU mediante Testigo Numérico FP64, Proyección Residual de Gram-Schmidt en $St(3, D)$ y Decodificación Causal CoT-First (`$0.00 USD`)

- **Fecha de certificación:** `2026-12-23`
- **Afiliación:** *Independent Research / POLYDIM-EinsofOS Research Initiative (Ariel García Traba)*
- **Hardware de verificación:** Nodo ALADIN (`192.168.100.21:11434`, CPU, `$0.00 USD`, cero APIs comerciales)
- **Modelos soberanos evaluados:** `einsof2-stiefel:1.5b-q8`, `gandalf-persona-v7:1.5b-q8`, `mvm-dispatcher:1.5b-q4`, `nomic-embed-text:latest` (`768-D`), `all-minilm:latest` (`384-D`)
- **Artefactos ejecutables:** `E:\PMTP\student_kit_einsof_pmtp\sovereign_1p5b_engine.py`, `E:\PMTP\student_kit_einsof_pmtp\einsof_pmtp_runner.py`, `E:\PMTP\student_kit_einsof_pmtp\test_sovereign_1p5b_limits_broken.py`, `E:\PMTP\talos_tap\vector_ensemble_router.py`
- **Resultado experimental:** `13/13` tests aprobados (`Exit Code 0`, `8` unitarios deterministas + `5` pruebas Red-Team en vivo sobre ALADIN).

---

## 1. Planteo del Problema: Por qué un SLM `1.5B` falla cuando se invoca como generador 1D aislado

En pruebas empíricas sobre CPU (`1.5B` cuantizado GGUF), un modelo pequeño utilizado como simple completador autorregresivo 1D exhibe dos modos de fallo estructurales:

1. **Modo de Fallo 1 — Deriva paramétrica de invariantes algebraicos:**
   Al consultar *«¿Qué garantiza $\|W^\top W - I_k\|_F \le 10^{-15}$ en $St(k,D)$ y qué NO garantiza?»* mediante `/api/generate` crudo (sin plantilla ChatML `{{- range .Messages }}` ni pre-ejecución simbólica), el modelo `1.5B` confundió la matriz identidad $I_k = [\delta_{ij}]$ con la matriz de todos unos $J_k = \mathbf{1}\mathbf{1}^\top$, o invirtió la negación sobre la ortogonalidad de columnas.
2. **Modo de Fallo 2 — Supresión léxica inducida por `repeat_penalty`, atención multicláusula difusa y bloqueo causal:**
   Al auditar un párrafo bilingüe multicláusula (`FUENTE` en inglés vs. `BORRADOR` en español: `SSRN APPROVED`, `HAL Awaiting moderation`, `arXiv awaiting endorsement cs.LG` frente a `ya endosado en arXiv`):
   - Un `repeat_penalty = 1.25` aplicado sobre la ventana `repeat_last_n = 64` penalizó los propios sustantivos propios del prompt (`arXiv`, `SSRN`, `HAL`, `endorsement`), desplazando la masa de probabilidad hacia sustantivos vecinos inexistentes (`"URL proporcionada por SSRN"`).
   - La evaluación simultánea de 3 entidades bilingües en un único paso de atención mezcló estados entre cláusulas.
   - Un esquema JSON con `"veredicto"` en primera posición (`{"veredicto": ..., "motivo": ...}`) obligó al transformador causal (cuya máscara triangular inferior impide atender a tokens futuros $j > i$) a comprometer el veredicto *antes* de extraer y comparar los estados.

---

## 2. Formulación Matemática de la Solución Soberana

### Proposición 1 (Pre-Condicionamiento por Testigo de Silicio FP64 + Doble Espacio Vectorial)
Sea $q$ una consulta formal sobre álgebra lineal, variedades de Stiefel/Grassmann o aritmética IEEE-754. En lugar de muestrear $y \sim p_\theta(y \mid q)$ directamente desde pesos cuantizados $\theta_{1.5\text{B}}$, definimos el operador compuesto:

$$\mathcal{G}_{\text{math}}(q) = \mathcal{V}_{\text{sym}}\!\left(p_\theta^{\text{ChatML}}\!\big(y \;\big|\; q,\, \mathcal{W}_{\text{FP64}}(q),\, \Pi_{St(r,D)}(\mathcal{R}_{768 \oplus 384}(q))\big)\right)$$

donde:
1. **$\mathcal{W}_{\text{FP64}}(q)$ (Testigo Numérico en Silicio):** ejecuta en IEEE-754 `float64` real antes de la generación:
   - $W \in \mathbb{R}^{D \times k}$ ($D=8, k=2$), retracción polar de orden 4:
     $$W_{t+1} = W_t\!\left(\frac{15}{8} I_k - \frac{5}{4} G_t + \frac{3}{8} G_t^2\right), \quad G_t = W_t^\top W_t$$
   - Verificación explícita de $I_2 = \mathrm{diag}(1,1)$ ($\delta_{ii}=1, \delta_{ij}=0$ para $i \neq j$) frente a $J_2 = \mathbf{1}\mathbf{1}^\top$ ($\|J_2 - I_2\|_F = \sqrt{2} \approx 1.414214 > 0$).
   - Asimetría rectangular ($k < D$): $\|W^\top W - I_2\|_F \le 10^{-15}$ mientras que $\|W W^\top - I_8\|_F = \sqrt{D - k} = \sqrt{6} \approx 2.449490 > 0$.
   - Testigo de cancelación catastrófica en `[1.0, 1e16, -1e16]`: suma compensada de Neumaier $= 1.0$ vs. suma flotante ingenua $= 0.0$.
2. **$\mathcal{R}_{768 \oplus 384}(q)$ (Recuperación Canónica Anti-Anisotropía):** selecciona los axiomas formales maximizando el coseno fusionado $\frac{1}{2}\cos_{768}(q, a_i) + \frac{1}{2}\cos_{384}(q, a_i)$ y retrae el marco conjunto $[v_q, v_{a_1}, \dots, v_{a_r}]$ sobre $St(r+1, 768)$ y $St(r+1, 384)$.
3. **$\mathcal{V}_{\text{sym}}$ (Compuerta Simbólica Fail-Closed con Jurado de Respaldo):** rechaza cualquier salida truncada (`done_reason != "stop"`), cualquier identificación no negada entre $I_k$ y $J_k$, cualquier negación falsa de la ortonormalidad de columnas o cualquier omisión de la distinción entre ortogonalidad geométrica y verdad factual, disparando una pasada de reparación en el segundo modelo `1.5B` si alguna restricción falla.

---

### Proposición 2 (Proyección Residual de Gram-Schmidt Ortogonal a la Entidad $P_e^\perp$ y Jurado Causal CoT-First en $St(3, D)$)
Sean $\{s_1, \dots, s_m\}$ las proposiciones atómicas extraídas de `FUENTE` y $\{c_1, \dots, c_n\}$ las afirmaciones atómicas de `BORRADOR` (preservando siglas técnicas como `cs.LG`, `.tex` y decimales).

1. **Emparejamiento híbrido y detección de entidades fantasma:**
   Cada afirmación $c_j$ se asocia con $s_{i^*(j)} = \arg\max_{i} \big[\frac{1}{2}\cos_{768}(c_j, s_i) + \frac{1}{2}\cos_{384}(c_j, s_i) + 0.40 \cdot J_{\text{anchor}}(c_j, s_i)\big]$.
   Si $c_j$ introduce una entidad propia o número ausente en $\bigcup_i \text{Anchors}(s_i)$, se clasifica determinísticamente como `NO_CONSTA_EN_FUENTE` sin posibilidad de alucinación.

2. **Aislamiento geométrico del predicado mediante residuo ortogonal a la entidad:**
   En embeddings de oraciones cortas, el vector unitario $v(s) \in S^{D-1}$ está dominado por la dirección semántica del sujeto/entidad compartida $e \in S^{D-1}$ (por ejemplo, `"Paper 1 SSRN"` o `"PostgreSQL 16"`), ocultando la variación del estado predicativo. Aplicando un paso de ortogonalización de Gram-Schmidt perpendicular a $e$:

   $$r(v) = \frac{P_e^\perp v}{\|P_e^\perp v\|_2} = \frac{v - (e^\top v)\, e}{\|v - (e^\top v)\, e\|_2} \in e^\perp \cap S^{D-1}$$

   y proyectando $r(v_s), r(v_c)$ sobre una base ortonormal de tres ejes de estado $U_{\text{state}} \in St(3, D)$ (`0: COMPLETADO`, `1: PENDIENTE`, `2: FALLIDO`, retraída mediante Newton-Schulz orden 4 con $\|U_{768}^\top U_{768} - I_3\|_F = 6.677 \times 10^{-16}$ y $\|U_{384}^\top U_{384} - I_3\|_F = 7.153 \times 10^{-16}$), se obtiene un clasificador continuo de estado inmune a colisiones sub-léxicas BPE (como `"exit"` en `"exit code 137"` frente a `"exitoso"` en castellano).

3. **Alineación causal CoT-first + Guardia Anti-Fuga de Span + Jurado 2-de-3:**
   En un decodificador causal con máscara triangular $M_{ab} = -\infty$ para $b > a$, exigir el orden de claves:
   ```json
   {
     "estado_fuente": "...",
     "categoria_fuente": "COMPLETADO|PENDIENTE|FALLIDO",
     "estado_afirmacion": "...",
     "categoria_afirmacion": "COMPLETADO|PENDIENTE|FALLIDO",
     "veredicto": "COINCIDE|CONTRADICE"
   }
   ```
   con `repeat_penalty = 1.02` permite al modelo `1.5B` condicionar `veredicto` sobre las categorías ya emitidas. Una guardia anti-fuga invalida extracciones donde `estado_afirmacion` cite tokens exclusivos de `HECHO_FUENTE`. Cuando el voto geométrico en $St(3,D)$ y `gandalf-persona-v7:1.5b-q8` discrepan, `einsof2-stiefel:1.5b-q8` actúa como tercer jurado de desempate, cerrando con una síntesis *closed-world* que solo puede citar entidades de `FUENTE` $\cup$ `BORRADOR`.

---

## 3. Evidencia Experimental Reproducible (`Exit Code 0`)

Comando ejecutado en Nodo 1 contra ALADIN (`192.168.100.21:11434`):
```powershell
py -3.15 E:\PMTP\talos_tap\test_vector_ensemble_router.py
py -3.15 E:\PMTP\student_kit_einsof_pmtp\test_sovereign_1p5b_limits_broken.py
```

Resultados observados en vivo (`13/13` OK, `$0.00 USD`):
- **Límite 1 (Stiefel e Identidad $I_k$):** `done_reason = "stop"`, `invariant_gate.passed = True`, $\|W_{768}^\top W_{768} - I_2\|_F \le 10^{-15}$, distinción exacta entre ortonormalidad FP64 de columnas, $W W^\top \neq I_D$ ($k < D$) y no-garantía de verdad factual.
- **Límite 1b (Generalización no vista — Acumulador de Neumaier):** explicación exacta de `[1.0, 1e16, -1e16] -> 1.0` frente a `0.0` en suma ingenua y Kahan clásico.
- **Límite 2 (Párrafo bilingüe SSRN / HAL / arXiv):** `SSRN APPROVED <-> aprobado` (`COINCIDE`), `HAL Awaiting moderation <-> esperando moderación` (`COINCIDE`), `arXiv awaiting endorsement cs.LG <-> ya endosado en arXiv` (`CONTRADICE`), `0` menciones alucinadas a `"URL"`.
- **Límite 2b (Red-Team multidominio + entidad fantasma):** `PostgreSQL 16 puerto 5432` (`COINCIDE`), `Juan Pérez TP2 pendiente <-> ya aprobó` (`CONTRADICE`), `cluster Kubernetes 9090` (`NO_CONSTA_EN_FUENTE`).
