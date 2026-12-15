# DFTHC-SOS High-B / Low-R Compression — Teoría y Práctica (ALADIN, 2026-12-14)

## 1. Principio Teórico (Rango-1 Compartido vs. Fragmentación de Bloques)
En la factorización Double-Factorized Tensor Hypercontraction Sum-of-Squares (DFTHC-SOS) para el tensor de dos electrones de FeMoCo ($N=76$, dimensión simétrica $N(N+1)/2 = 2926$):
- El truncamiento espectral exacto a rango $K = R \cdot C \in [380, 400]$ alcanza error Frobenius $\mathrm{top} \in [0.00413, 0.00523]\text{ Ha}$, muy por debajo del umbral objetivo $\le 0.020\text{ Ha}$.
- Fragmentar en muchos bloques $R$ con pocos vectores rango-1 por bloque ($B/C \approx 2.7$, p. ej. $(9,127,46)$ o $(40,44,16)$) impone un cuello de botella de subespacio que estanca el error continuo en $\mathrm{cont\_err2} \approx 0.14026\text{--}0.27041\text{ Ha}$.
- Colapsar a **bajo $R$ / alto $B$** ($R=1$, $B \in [320, 420]$ compartidos globalmente sobre los $C=K$ factores) elimina la fragmentación de subespacio, reduce las palabras de ángulo $A = 76 + R\cdot B$ en hasta $3\times$ respecto a $(9,127,46)$ y $8\times$ respecto al baseline $(65,60,60)$, y recorta `Q_est` en `-34.1%` a `-36.6%` según `SpinFreeData_V1(beta=8)`.

## 2. Evidencia Empírica en Silicio (Nodo Linux AVX2 `ALADIN`)
Script: `src/polydim_dfthc_sweep_v2.py` (`n_procrustes=6`, `n_lbfgs=300`, `OMP_NUM_THREADS=2`, log `dfthc_sweep_v2.log`, Exit Code 0).

| Config `(R, B, C)` | `K = R*C` | `A = 76+R*B` | `top (Ha)` | `cont_err2 (Ha)` | Tiempo (s) | `Q_est (brot=8)` | `T_heur (brot=8)` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `(65, 60, 60)` baseline | 3900 | 3976 | — | — | — | 674 | 12557 |
| `(9, 127, 46)` V1 best | 414 | 1219 | 0.00351 | 0.14026 | 67.7 | 697 | 5432 |
| `(4, 192, 100)` V2 | 400 | 844 | 0.00413 | 0.09904 | 104.1 | 427 | 8831 |
| `(1, 320, 380)` V2 | 380 | 396 | 0.00523 | 0.08932 | 116.7 | 443 | 11745 |
| `(2, 256, 200)` V2 | 400 | 588 | 0.00413 | 0.08055 | 115.7 | 428 | 10510 |
| `(1, 384, 380)` V2 | 380 | 460 | 0.00523 | 0.07560 | 164.3 | 444 | 13329 |
| **`(1, 420, 400)` V2 best** | **400** | **496** | **0.00413** | **0.06774** | **124.3** | **444** | **14691** |

- **Reducción verificada:** `cont_err2` cayó de `0.14026 Ha` a **`0.06774 Ha`** (`-51.7%`), confirmando descenso monótono con $B$ en $R=1$ (`320 -> 0.08932`, `384 -> 0.07560`, `420 -> 0.06774`).
- **Brecha remanente (honestidad radical):** aún por encima de `<= 0.020 Ha` (`candidates/` vacío). Próximo paso práctico: barrer $R=1, B \in [512, 640, 768]$ o inicialización ISDF/Cholesky-THC + mayor presupuesto L-BFGS-B.
