# SOTA Eval 2026-12-23 — ALADIN `ID=24452` y Backlog (`2026-10..12`)

- **Generado:** `2026-12-23` (banco aislado Python/NumPy; DLLs productivas intactas).
- **Lote `ID=24452` (`acknowledged=True` tras esta auditoría):**
  - `151244` `zenodo.25557610` — *WCC SAL Benchmark (QEMU emulation-fidelity)*: relevante como referencia metodológica para validar que emulación != silicio físico (alineado con Regla 1).
  - `151245` `zenodo.25562544` — *Euclidean FRG Truncation & Pre-Geometric Area-Form*: referencia teórica (sin acción en kernels).
  - `151246` `doi:10.1002/qute.202501024` — *Continuously-Coupled Reconfigurable PhotonicChips with QML*: referencia teórica fotónica/QML.

## Resultados de Silicon Lab (Exit Code 0, sin tocar producción)
1. **`arXiv:2612.03409v1` — Indefinite Stiefel QR (`Q^T A Q = J`):**
   - `n=128, k=16, sig=(12,4)`: `defect=1.520e-15`, `recon=1.614e-16`, `lat=7.623ms`.
   - Red-Team: `{"NaN_input": "BLOCKED(NON_FINITE_INPUT)", "Inf_input": "BLOCKED(NON_FINITE_INPUT)", "Null_vector": "BLOCKED(DEGENERATE_NULL_VECTOR_COL_0)", "Signature_flip": "BLOCKED(SIGNATURE_MISMATCH_COL_0)"}`.
2. **`openalex:W7253927995` — Certified Quantized KV Cache Reads:**
   - `seq=2048, d=128, tol=3.969`:
   - `loose_fallback=2048/2048` (violaciones `0`) vs `tight_fallback=2048/2048` (violaciones `0`).
   - Ahorro de lectura FP16: **`0 B`** (`0.00%` menos fetches).
3. **`zenodo.24801450` — Haar-Stiefel Bilipschitz Width (`d=32`):**
   - Validación rápida de estabilidad de condición en `m in [32,48,56,64,96]`.

## Decisión
- **Adoptar como módulo candidato (experimental):** certificado KV-cache `L2` tight (`W7253927995`) e `indefinite_qr_retract` fail-closed (`arXiv:2612.03409v1`) en test suite aislada.
- **No tocar producción (`libpmtp_core.dll` / `libpmtp_pob.dll`)** hasta benchmark AVX2/C++20 comparativo.


## Cierre certificado (`pytest` aislado)
- `E:\PMTP\tests\test_sota_20261223_indefinite_qr.py` + `E:\PMTP\tests\test_sota_20261223_kv_cert_int8.py`: **`12 passed in 0.18s`** (`task-49`).
- **Sweep KV-cache `W7253927995` (`seq=2048, d=128, tol=4.098`):**
  - `INT4 g=128/32/16`: `2048/2048` fallback (`-26.56%` a `-37.50%` neto vs FP16) — **rechazado bajo cota determinista estricta**.
  - `INT8 g=128`: `0/2048` fallback, `0` violaciones, **`+48.44%` neto vs FP16** (`4 B/v` metadata) — **aprobado en banco aislado**.
- PG16: `active_vault`, `key_name = 'ALADIN_SOTA_BACKLOG_20261223_CERTIFIED'`.
