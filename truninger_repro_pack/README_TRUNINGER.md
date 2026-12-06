# Paquete de Reproducción Externa — POLYDIM + Mathesis + Helena + QPU (`ibm_fez`)

- **Revisor externo:** Rafael Loré Truninger (`rlore@comway.com.ar`)
- **Protocolo:** Semilla fija (`SEED=20261203`), ejecución determinista, intervalos de confianza bootstrap 95% y control negativo por permutación de etiquetas.
- **Costo:** `$0.00 USD` (ejecutable en Kaggle CPU/T4 o local).

## Ejecución en 1 comando
```bash
python run_all_truninger_repro.py
```

## Contenido verificado (4 ítems solicitados)
1. **Helena PNG (`128x64` RGBA lossless IEEE-754 FP64)**:
   - Codificador/decodificador sin dependencias externas (solo `zlib`/`struct`/`numpy`) para $D=4096$ (`32,768 B` crudos).
   - Verifica error máximo absoluto `0.0`, `CosSim = 1.0` y defecto Stiefel `<= 1e-15`.
   - *Nota honesta:* El conteo `258 tokens` corresponde a la especificación oficial de tile de visión Gemini (`<= 384x384`); la captura del campo `usage` crudo en vivo requiere clave de API del proveedor.
2. **Track 3 AML (Detector de subespacio Stiefel $St(8, 64)$)**:
   - Generador sintético reproducible con semilla fija, partición estratificada 70/30 sin fuga (*fit* exclusivo sobre transacciones lícitas de *train*).
   - Reporta ROC-AUC + IC bootstrap 95% + control negativo con etiquetas permutadas (esperado $\approx 0.50$).
3. **QPU `ibm_fez` (`dbmcj2l8mdtc73d7nuqg`, Mermin $N=5$)**:
   - Post-procesamiento reproducible sobre telemetría registrada (`64,000` shots, $M_5 = 13.364$ vs cota clásica $4.0$) + inversión dual TREX ($\gamma=1.0482$) y Pauli-Lindblad ($\gamma=1.0606$).
   - *Nota honesta:* Los bitstrings crudos por shot deben exportarse desde IBM Quantum con el `job_id` oficial si se requiere recalcular correladores desde cero.
4. **Mathesis nativo (`.mth` $\to$ PE32+/ELF64) vs NumPy**:
   - Compila `truninger_bench_d64.mth` con `Mathesis/mthc.py`, verifica tamaño del binario (`KB`) y `Exit Code 0`, y mide mediana + IC bootstrap 95% en arranque en frío contra Python + NumPy.
