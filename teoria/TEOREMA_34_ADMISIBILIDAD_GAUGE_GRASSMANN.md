# Teorema 34: Separación de Compuertas de Admisibilidad, Ambigüedad de Gauge $O(k)$ en $\mathrm{Gr}(k,D)$ y Desacoplamiento Riemanniano

**Estado:** Verificado en Silicio (`Exit Code 0`, `pytest`: `13 passed in 14.56s`) | **Origen:** `/deep-council` (2026-12-03, `76.92%` supermayoría + auditoría hostil `perplexity/sonar-pro` + `Rondas 1–10c`)  
**Código Fuente Asociado:** [`pmtp/pmtp_admissibility.py`](../pmtp/pmtp_admissibility.py), [`pmtp/pmtp_riemannian_stiefel.py`](../pmtp/pmtp_riemannian_stiefel.py), [`mthc.py`](../mthc.py), [`tests/test_admissibility_gate.py`](../tests/test_admissibility_gate.py), [`tests/test_riemannian_and_mthc_loop.py`](../tests/test_riemannian_and_mthc_loop.py)

---

## 1. Enunciado Formal (Teorema 34 — Compuerta de Admisibilidad en 3 Niveles)

Sea $X \in \mathbb{R}^{D \times k}$ un objeto latente transmitido, $R(X)$ su retracción polar/QR, y $f_r$ el mapa de interpretación del receptor. Se definen tres predicados lógicamente independientes:
1. **$\text{Gate 1}$ (Compilabilidad / Finitud):** $X$ es finito y compilable por `.mth` / `PmtpCompactHeader`.
2. **$\text{Gate 2}$ (Validez en Variedad de Stiefel):** $R(X) \in \mathrm{St}(k,D) \iff \|R(X)^\top R(X) - I_k\|_\infty \le \varepsilon_{\text{St}}$.
3. **$\text{Gate 3}$ (Preservación Semántica / Resolución de Gauge):** $d(f_r(R(X)), y_{\text{intended}}) \le \varepsilon_{\text{sem}}$.

**Proposición 34.1 (No-Implicación):** $\text{Gate 1} \land \text{Gate 2} \not\Rightarrow \text{Gate 3}$.
- *Contraejemplo $\mathrm{St}(1,2)$:* La rotación ortogonal $Q = \begin{bmatrix}0 & -1\\ 1 & 0\end{bmatrix} \in O(2)$ satisface $Q x \in \mathrm{St}(1,2)$, pero invierte las etiquetas de un clasificador lineal $g(x)$.
- *Contraejemplo de Ambigüedad de Gauge ($U \mapsto UQ, Q \in O(k)$):* $U$ y $UQ$ generan el mismo subespacio, pero un receptor *basis-sensitive* intercambia coordenadas. Por ello `PmtpAdmissibilityGate` separa el modo `basis_fixed` (con fijación canónica de signo) del modo `grassmann_quotient` sobre $\mathrm{Gr}(k,D) = \mathrm{St}(k,D)/O(k)$.

**Proposición 34.2 (Desacoplamiento Riemanniano y Compilación $O(1)$):**
- En ajuste fino sobre $\mathrm{St}(D,r)$, el *weight decay* desacoplado tipo AdamW **no debe aplicarse sobre $Q \in \mathrm{St}(D,r)$** (la retracción lo anula o distorsiona), sino exclusivamente sobre factores de escala Frobenius libres (`riemannian_step_with_decoupled_scale`), con transporte paralelo de momentos entre espacios tangentes $T_Q\mathrm{St}(D,r)$.
- En compilación nativa `.mth` (`mthc.py`), la emisión de bucle nativo x86_64 (`REPEAT=N` en registro `r14d`) sostiene $N=5000$ retracciones verificadas en hardware con tamaño binario $O(1)$ ($<16\,\text{KB}$) y `Exit Code 0`.
