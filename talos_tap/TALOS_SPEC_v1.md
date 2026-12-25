# TALOS Specification v1.0 (`talos.ir.v1`)

> **Proyecto:** `TALOS` (`TALOS-IN` + `TALOS-TAP`)  
> **Afiliación:** Independent Research / POLYDIM-EinsofOS Research Initiative (Ariel García Traba)  
> **Estado:** `APPROVED_BY_ARIEL` (PG16 `active_vault`, `key_name = 'TALOS_PROJECT_IDENTITY_20261222'`)  
> **Linaje:** `E:\PMTP\transducer_t2`, `E:\PMTP\pmtp_latent_coupler.py`, `Polydim-Einsof/MVM-Dispatcher-Qwen2.5-1.5B`

---

## 1. Arquitectura General (Núcleo Único, Adaptadores Finos)

`TALOS` separa estrictamente el **bus canónico interno** (`TALOS-IR`) de los **adaptadores de borde** por destino, evitando acoplar el protocolo a un proveedor o checkpoint específico:

- **`TALOS-IN`:** Transductor **sin tokenizador** que convierte bytes UTF-8 crudos en una matriz latente sobre la variedad de Stiefel `St(k, D)` en FP64 junto con un **sideband exacto sin pérdida** (SHA-256, BLAKE2s y literales exactos).
- **`TALOS-TAP`:** Servidor MCP (`stdio`, JSON-RPC 2.0) que sirve como *derivación / toma directa* entre `TALOS-IR`, `MathesisDuckVM` (`.mth` en tiempo real, cero compilación) y el LLM destino mediante 3 adaptadores finos.

```text
  UTF-8 crudo ──► TALOS-IN ──► TALOS-IR (talos.ir.v1)
                                 ├── Tensor St(k,D) FP64 en SHM (SLAB_ID)
                                 ├── Sideband exacto (SHA-256 + BLAKE2s + literales)
                                 └── .mth opcional (MathesisDuckVM)
                                        │
                  ┌─────────────────────┼─────────────────────┐
                  ▼                     ▼                     ▼
           NativeKVAdapter     PrefixCacheAPIAdapter   McpCompactAdapter
          (open-weights KV)     (APIs cerradas opacas)  (Ghost <= 99 floats)
```

---

## 2. Contrato Canónico `talos.ir.v1`

Implementado en [talos_ir.py](file:///E:/PMTP/talos_tap/talos_ir.py) reutilizando `canonical_json_bytes`, `sha256_hex` y `compute_model_fingerprint` de [schema_t2.py](file:///E:/PMTP/transducer_t2/schema_t2.py).

| Campo | Tipo | Invariante |
|---|---|---|
| `schema` | `str` | Constante `"talos.ir.v1"` |
| `ir_id` | `str` | `"talos_" + blake2s(slab_id:raw_sha256, 8B)` |
| `slab_id` | `str` | No vacío; puntero SHM (cero volcado 1D inline) |
| `manifold` | `str` | `"St(k,D)/fp64+procrustes_R0"` |
| `shape` | `[int, int]` | `[D, k]` con `D >= k >= 1` |
| `dtype` | `str` | `"float64"` |
| `stiefel_defect` | `float` | `\|\|X^T X - I_k\|\|_F <= 1e-12` (objetivo FP64 `<= 1e-15`, suma compensada `math.fsum`) |
| `sideband` | `SidebandEnvelope` | `raw_len_bytes`, `raw_sha256`, `raw_blake2s`, `exact_literals`, `encoding="utf-8"` |
| `mth_source` | `str \| None` | Programa `.mth` opcional para `MathesisDuckVM` |
| `source_model_fingerprint` | `str \| None` | Huella ABI inmutable `(model_id, n_layers, d_model, n_kv_heads, head_dim, rope_theta, sliding_window)` |

### Puertas de Admisibilidad (Fail-Closed)
1. **Gate 1 (Integridad / Sideband):** `raw_len_bytes`, `SHA-256` y `BLAKE2s` coinciden bit-a-bit; JSON canónico con `allow_nan=False`.
2. **Gate 2 (Geometría `St(k,D)`):** matriz 2D finita (sin `NaN`/`Inf`), forma exacta y defecto Frobenius no normalizado `<= 1e-12` (retracción polar de orden 4).
3. **Gate 3 (Alineación Semántica — Empírica):** **NO** queda garantizada por Gate 1 + Gate 2. Debe demostrarse por evaluación causal `true_ctx` vs `shuffled_ctx` con IC 95% pareado (bootstrap) y divergencia de `pred_clean`.

---

## 3. Los 3 Adaptadores de Borde ([adapters.py](file:///E:/PMTP/talos_tap/adapters.py))

1. **`NativeKVAdapter` (open-weights propios: PyTorch/HF, vLLM, SGLang, llama.cpp):**
   - Acceso físico real a `past_key_values` capa por capa (`[1, n_kv_heads, k_slots, head_dim]`) y/o `inputs_embeds`.
   - **Bloqueo cross-model:** rechaza (`ValueError`) si `source_model_fingerprint != target.fingerprint`, salvo que `has_calibrated_bridge=True` o `allow_uncalibrated_cross_model=True` (emitiendo advertencia explícita `CROSS_MODEL_BRIDGE_ACTIVE`).
2. **`PrefixCacheAPIAdapter` (APIs cerradas: Gemini, Claude, OpenAI, DeepSeek, Qwen API):**
   - **Frontera honesta (`raw_kv_accessible: False`):** ninguna API cerrada expone tensores K/V crudos ni `inputs_embeds`.
   - Mantiene un **prefijo estático byte-idéntico** (verificado por `static_prefix_sha256`), etiqueta el envoltorio según proveedor (`cachedContents` en Gemini, `cache_control: ephemeral` en Claude, prefijo determinista + `prompt_cache_key` opcional en OpenAI/DeepSeek/Qwen API), adjunta opcionalmente **`Helena PNG`** RGBA (`encode_ir_to_helena_png`, CRC válido, stdlib) y envía solo el handle compacto `TALOS_REF` en la cola dinámica.
3. **`McpCompactAdapter` (MCP universal — Guardia Ghost):**
   - Rechaza (`ValueError`) cualquier `output_reg` inline con más de `99` elementos, forzando el intercambio por `SLAB_ID`.

---

## 4. Servidor MCP (`stdio`, JSON-RPC 2.0)

Implementado en [talos_tap_mcp.py](file:///E:/PMTP/talos_tap/talos_tap_mcp.py) y registrado como `talos_tap` en `mcp_config.json`.

| Tool | Función |
|---|---|
| `talos_in` | Convierte `raw_utf8` en `TalosIR` + portador `St(k,D)` FP64 determinista (retracción orden 4) y lo guarda en el registro acotado (`MAX_SLABS=256`). |
| `talos_attach_adapter` | Vincula un `slab_id` a `native_kv`, `api_bridge` (`gemini`/`claude`/`openai`/`deepseek`/`qwen_api`) o `mcp_compact`. Por defecto omite el base64 completo del PNG en respuestas MCP (solo metadata + SHA-256). |
| `talos_eval_mth` | Ejecuta `.mth` en silicio real vía `einsof_mvm_lab.mathesis_duck_vm.MathesisDuckVM` (cero compilación). |
| `talos_list_slabs` | Lista `SLAB_ID`, `shape`, `stiefel_defect` y prefijo SHA-256 sin volcar tensores 1D. |

### Verificación Local (Exit Code 0)
- [test_talos_tap.py](file:///E:/PMTP/talos_tap/test_talos_tap.py): `13/13 PASS` (`6` positivos + `7` sabuesos Red-Team), `stiefel_defect = 8.184e-16`, `HELENA_PNG_CRC bytes = 2141`.
- [test_talos_tap_mcp.py](file:///E:/PMTP/talos_tap/test_talos_tap_mcp.py): `9/9 PASS`, incluyendo `MathesisDuckVM` real (`status=PASS ops=3 defect=3.153e-16`) y rechazo fail-closed de `.mth` inválido, mismatch cross-model y fuga 1D Ghost.

---

## 5. Evidencia Empírica Honesta (Tabla de Ablación v2 / v3)

### `v2` — `kaggle_output_v2/result.json` (`Qwen/Qwen2.5-0.5B-Instruct`, Tesla T4, `n_eval=120`)
- `text_baseline`: `NLL=5.4972`, `EM_norm=0.2250`.
- `trained_polar_wr`: `NLL=3.8390`, `EM_norm=0.0333`, `ΔNLL vs shuf = -0.0047 [-0.0136, +0.0037]` (nulo).
- `trained_cocom_lora`: `NLL=3.4261`, `EM_norm=0.0250`, `ΔNLL vs shuf = -0.0010 [-0.0034, +0.0010]` (nulo).
- `swap_cross_fam` (`SmolLM2-360M`, zero-retrain): `EM_norm=0.0083` → confirma necesidad de `model_fingerprint` estricto en `NativeKVAdapter`.

### `v3` — `kaggle_output_v3/result_v3.json` (`Qwen/Qwen2.5-0.5B-Instruct`, Tesla T4, `n_train=1500`, `n_eval=120`)
`defect_fp64_polished = 2.4988403046686813e-15`, `defect_fp32_cast = 1.711105721501523e-06`.

| Brazo | NLL | EM_norm | F1 | CA | `val_prefix_cos` (ep4) | `pred_clean != shuf` | `ΔNLL (true - shuf)` [95% CI] |
|---|---:|---:|---:|---:|---:|---:|---|
| `no_context` | `8.5796` | `0.0000` | `0.0643` | `0.1083` | — | — | — |
| `text_baseline` | `5.1039` | `0.2333` | `0.4236` | `0.7000` | — | — | — |
| `byte_polar_wr_v3` | `3.8668` | `0.0500` | `0.1244` | `0.0667` | `0.999988` | `3/120` | `-0.0026 [-0.0069, +0.0014]` |
| `byte_cocom_lora_v3` | `3.3807` | `0.0500` | `0.1298` | `0.0500` | `0.999909` | `0/120` | `-0.0002 [-0.0011, +0.0007]` |
| `chunk_pool_polar_wr` | `2.9943` | `0.0917` | `0.1571` | `0.1167` | `0.465408` | `53/120` | `+0.0216 [-0.0353, +0.0768]` |

**Causas raíz aisladas en `v3`:**
1. **`BUG-1` (`l_shuf` asimétrico):** `nll_shuf` estaba bajo `torch.no_grad()` + `.detach()`, anulando el gradiente contrastivo (`shuf_hinge` clavado en `~0.4996`).
2. **`BUG-2` (KL dominante):** `kl_weight * kl ≈ 3.75` dominaba `ce ≈ 2.9` sin reconstrucción léxica del contexto.
3. **`ARCH-3` (Cuello de capa 0):** inyectar `32×128` slots promediados solo en `inputs_embeds` con lector congelado impide copiar entidades/cifras inéditas.

---

## 6. Experimento Activo `v4` (`agt1973gmailcom/polydim-t2-semantic-v4-kv-tap`)

- **Script:** [t2_semantic_bench_v4.py](file:///E:/PMTP/transducer_t2/kaggle_kernel_v4/t2_semantic_bench_v4.py)
- **Estado:** `KernelWorkerStatus.RUNNING` en Kaggle Tesla T4 (al 2026-12-22 17:40 -03:00).
- **Cambios:** `l_shuf` simétrico sin `detach` (clamped `12.0`), pérdida auxiliar de reconstrucción de contexto (`ae_weight=0.5`), y ablación de 4 brazos comparando **KV-tap por capa (`DynamicCache.update`)** vs **`inputs_embeds` + `LinearLoRA` (rank=8 en `q_proj`/`v_proj`)** en codificadores `byte` y `chunk_pool`.
- **Dry-run local CPU:** `TALOS_V4_DONE EXIT_CODE=0` (`d_shuf > 0` en los 4 brazos desde época 1).

---

## 7. Referencia Auxiliar Verificada
- **`Polydim-Einsof/MVM-Dispatcher-Qwen2.5-1.5B` (v4):** `json_valid_rate = 1.0`, `tool_acc = 0.9712` (vs `0.0385` base), `mvm_id_acc = 0.7981` (vs `0.1827` base), `safe_flag_acc = 0.9808`, `EXIT_CODE=0`. Candidato directo para enrutamiento natural → `.mth` frente a `talos_eval_mth`.
