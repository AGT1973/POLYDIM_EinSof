#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
POLYDIM Standard-Format Model Packager & Zero-Custom-Loader Certifier
=====================================================================
Empaqueta, fusiona y certifica modelos POLYDIM-Einsof en formatos 100% ESTÁNDAR:
  1. Hugging Face `safetensors` (pesos fusionados + retracción polar Stiefel orden 4
     horneada en FP64, sin `auto_map` ni `trust_remote_code=True`).
  2. `GGUF` v2/v3 estándar (validación binaria pura sin dependencias externas:
     magic GGUF, arquitectura upstream `llama.cpp`/`ollama`, `tokenizer.chat_template`,
     cero ops/cargadores propietarios).

Regla 1: Ningún defecto se hardcodea; todos los defectos de isometría Stiefel y
         chequeos NaN/Inf se miden dinámicamente sobre los bytes reales del tensor.
"""

from __future__ import annotations

import json
import math
import os
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# Arquitecturas Hugging Face upstream soportadas nativamente con trust_remote_code=False
STANDARD_HF_ARCHITECTURES = frozenset({
    "LlamaForCausalLM",
    "Qwen2ForCausalLM",
    "Qwen2MoeForCausalLM",
    "Qwen3ForCausalLM",
    "Qwen3MoeForCausalLM",
    "GemmaForCausalLM",
    "Gemma2ForCausalLM",
    "Gemma3ForCausalLM",
    "Gemma3ForConditionalGeneration",
    "Gemma4ForCausalLM",
    "Gemma4ForConditionalGeneration",
    "MistralForCausalLM",
    "MixtralForCausalLM",
    "DeepseekV2ForCausalLM",
    "DeepseekV3ForCausalLM",
    "GlmForCausalLM",
    "Glm4ForCausalLM",
    "GraniteForCausalLM",
    "GraniteMoeForCausalLM",
    "Phi3ForCausalLM",
    "Phi4ForCausalLM",
    "CohereForCausalLM",
    "Starcoder2ForCausalLM",
    "GPTNeoXForCausalLM",
    "Olmo2ForCausalLM",
})

# Arquitecturas GGUF estándar soportadas nativamente por llama.cpp y Ollama sin cargador custom
STANDARD_GGUF_ARCHITECTURES = frozenset({
    "llama",
    "qwen2",
    "qwen2moe",
    "qwen3",
    "qwen3moe",
    "gemma",
    "gemma2",
    "gemma3",
    "gemma4",
    "deepseek2",
    "deepseek",
    "chatglm",
    "glm4",
    "granite",
    "granitemoe",
    "phi3",
    "mistral",
    "mistral3",
    "command-r",
    "starcoder2",
    "internlm2",
    "falcon",
    "mpt",
    "olmo2",
    "nomic-bert",
})

# Claves prohibidas en config.json si queremos garantizar trust_remote_code=False
FORBIDDEN_CUSTOM_LOADER_KEYS = frozenset({
    "auto_map",
    "_auto_class",
    "custom_loader",
    "polydim_custom_loader",
})

_SAFETENSORS_DTYPE_INFO: Dict[str, Tuple[Optional[np.dtype], int]] = {
    "F64": (np.dtype("<f8"), 8),
    "F32": (np.dtype("<f4"), 4),
    "F16": (np.dtype("<f2"), 2),
    "BF16": (None, 2),
    "I64": (np.dtype("<i8"), 8),
    "I32": (np.dtype("<i4"), 4),
    "I16": (np.dtype("<i2"), 2),
    "I8": (np.dtype("<i1"), 1),
    "U64": (np.dtype("<u8"), 8),
    "U32": (np.dtype("<u4"), 4),
    "U16": (np.dtype("<u2"), 2),
    "U8": (np.dtype("<u1"), 1),
    "BOOL": (np.dtype("?"), 1),
}

_C1, _C2, _C3, _C4 = -0.5, 3.0 / 8.0, -5.0 / 16.0, 35.0 / 128.0


def _horner_polar_order4(E: np.ndarray) -> np.ndarray:
    eye = np.eye(E.shape[0], dtype=np.float64)
    P = _C4 * E + _C3 * eye
    P = E @ P + _C2 * eye
    P = E @ P + _C1 * eye
    return E @ P + eye


def project_stiefel_polar_order4_fp64(W: np.ndarray) -> Tuple[np.ndarray, float, float]:
    """
    Retracción polar exacta orden 4 en FP64 sobre St(k, D) (acepta matrices altas o anchas).
    Retorna (Q_fp64, defect_inf, defect_frob) medidos dinámicamente en silicio.
    """
    W64 = np.asarray(W, dtype=np.float64)
    if W64.ndim != 2 or min(W64.shape) == 0:
        raise ValueError(f"Se requiere matriz 2D no vacía, recibido shape={W64.shape}")
    if not np.all(np.isfinite(W64)):
        raise ValueError("Valores no finitos (NaN/Inf) detectados antes de retracción Stiefel.")

    transposed = W64.shape[0] < W64.shape[1]
    M = W64.T if transposed else W64
    _, r = M.shape
    eye_r = np.eye(r, dtype=np.float64)

    G = 0.5 * ((M.T @ M) + (M.T @ M).T)
    E = G - eye_r
    rho = float(np.linalg.norm(E, "fro"))

    if rho <= 0.35:
        Q = M @ _horner_polar_order4(E)
    else:
        Q_qr, R = np.linalg.qr(M, mode="reduced")
        U, _, Vt = np.linalg.svd(R, full_matrices=False)
        Q = Q_qr @ (U @ Vt)

    best_Q = Q
    best_inf = float(np.max(np.abs((Q.T @ Q) - eye_r)))
    for _ in range(4):
        G_cur = Q.T @ Q
        E_cur = 0.5 * (G_cur + G_cur.T) - eye_r
        cur_inf = float(np.max(np.abs(E_cur)))
        if cur_inf < best_inf:
            best_inf = cur_inf
            best_Q = Q
        if cur_inf <= 5.0e-16:
            break
        Q = Q @ _horner_polar_order4(E_cur)

    Q = best_Q
    diff = (Q.T @ Q) - eye_r
    defect_inf = float(np.max(np.abs(diff)))
    defect_frob = float(np.linalg.norm(diff, "fro"))
    if transposed:
        Q = Q.T
    return np.ascontiguousarray(Q, dtype=np.float64), defect_inf, defect_frob


def _fp32_to_bf16_bytes(arr_f32: np.ndarray) -> bytes:
    """Convierte float32 little-endian a bfloat16 (round-to-nearest-even) sin depender de torch."""
    u32 = np.ascontiguousarray(arr_f32, dtype="<f4").view("<u4")
    # Round-to-nearest-even en los 16 bits altos
    rounding_bias = ((u32 >> 16) & np.uint32(1)) + np.uint32(0x7FFF)
    bf16 = ((u32 + rounding_bias) >> 16).astype("<u2")
    return bf16.tobytes()


def _bf16_bytes_to_fp32(raw: bytes, shape: List[int]) -> np.ndarray:
    u16 = np.frombuffer(raw, dtype="<u2")
    u32 = u16.astype("<u4") << np.uint32(16)
    return u32.view("<f4").reshape(shape)


def write_standard_safetensors(
    tensors: Dict[str, np.ndarray],
    out_path: str | Path,
    metadata: Optional[Dict[str, str]] = None,
    storage_dtype: str = "F32",
) -> Dict[str, Any]:
    """
    Escribe un archivo `.safetensors` 100% conforme a la especificación oficial
    Hugging Face safetensors (header uint64 LE + JSON UTF-8 + buffers contiguos).
    """
    if storage_dtype not in ("F64", "F32", "F16", "BF16"):
        raise ValueError(f"storage_dtype no soportado: {storage_dtype}")
    if not tensors:
        raise ValueError("No se puede escribir un archivo safetensors vacío.")

    header: Dict[str, Any] = {}
    if metadata:
        header["__metadata__"] = {str(k): str(v) for k, v in metadata.items()}

    chunks: List[bytes] = []
    offset = 0
    for name in sorted(tensors.keys()):
        arr = np.asarray(tensors[name])
        if np.issubdtype(arr.dtype, np.floating) and not np.all(np.isfinite(arr)):
            raise ValueError(f"Tensor '{name}' contiene NaN/Inf; bloqueado antes de serializar.")
        if storage_dtype == "F64":
            buf = np.ascontiguousarray(arr, dtype="<f8").tobytes()
        elif storage_dtype == "F32":
            buf = np.ascontiguousarray(arr, dtype="<f4").tobytes()
        elif storage_dtype == "F16":
            buf = np.ascontiguousarray(arr, dtype="<f2").tobytes()
        else:
            buf = _fp32_to_bf16_bytes(np.asarray(arr, dtype="<f4"))
        end = offset + len(buf)
        header[name] = {
            "dtype": storage_dtype,
            "shape": list(arr.shape),
            "data_offsets": [offset, end],
        }
        chunks.append(buf)
        offset = end

    header_bytes = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as f:
        f.write(struct.pack("<Q", len(header_bytes)))
        f.write(header_bytes)
        for c in chunks:
            f.write(c)

    return {
        "path": str(out),
        "bytes": out.stat().st_size,
        "tensor_count": len(tensors),
        "storage_dtype": storage_dtype,
        "header_bytes": len(header_bytes),
    }


def bake_stiefel_safetensors(
    base_weights: Dict[str, np.ndarray],
    lora_adapters: Dict[str, Tuple[np.ndarray, np.ndarray, float, int]],
    out_dir: str | Path,
    base_config: Dict[str, Any],
    apply_stiefel_retraction: bool = True,
    storage_dtype: str = "F32",
    tokenizer_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Hornea/fusiona un adaptador POLYDIM LoRA/Stiefel directamente en pesos estándar
    Hugging Face `safetensors`:
      W_merged = W_0 + (alpha / r) * (B @ A)
    Si `apply_stiefel_retraction=True`, aplica retracción polar orden 4 en FP64
    preservando la energía de Frobenius del bloque lineal, produciendo pesos 100%
    estándar con `trust_remote_code=False` (cero cargador personalizado).
    """
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # Sanitizar config.json: eliminar cualquier cargador personalizado
    clean_config = dict(base_config)
    stripped_keys = []
    for k in list(clean_config.keys()):
        if k in FORBIDDEN_CUSTOM_LOADER_KEYS:
            clean_config.pop(k, None)
            stripped_keys.append(k)

    archs = clean_config.get("architectures") or []
    if not archs or not all(a in STANDARD_HF_ARCHITECTURES for a in archs):
        raise ValueError(
            f"Arquitectura no estándar en base_config.architectures={archs}. "
            "Para compatibilidad universal sin custom loaders debe ser una clase AutoModelForCausalLM estándar."
        )

    baked_tensors: Dict[str, np.ndarray] = {}
    stiefel_metrics: Dict[str, Dict[str, float]] = {}

    for name, W0 in base_weights.items():
        W64 = np.asarray(W0, dtype=np.float64)
        if not np.all(np.isfinite(W64)):
            raise ValueError(f"Peso base '{name}' contiene NaN/Inf.")

        if name in lora_adapters:
            lora_A, lora_B, alpha, r = lora_adapters[name]
            if r <= 0:
                raise ValueError(f"Rango LoRA inválido r={r} en '{name}'.")
            A64 = np.asarray(lora_A, dtype=np.float64)
            B64 = np.asarray(lora_B, dtype=np.float64)
            if not (np.all(np.isfinite(A64)) and np.all(np.isfinite(B64))):
                raise ValueError(f"Adaptador LoRA en '{name}' contiene NaN/Inf.")
            delta = (float(alpha) / float(r)) * (B64 @ A64)
            if delta.shape != W64.shape:
                raise ValueError(f"Shape mismatch en '{name}': base={W64.shape}, delta={delta.shape}")
            W_merged = W64 + delta

            if apply_stiefel_retraction and W_merged.ndim == 2 and min(W_merged.shape) >= 2:
                # Preservación exacta de energía de Frobenius: W_final = gamma * Polar4(W_merged)
                energy_before = float(np.linalg.norm(W_merged, "fro"))
                Q, defect_inf, defect_frob = project_stiefel_polar_order4_fp64(W_merged)
                q_energy = float(np.linalg.norm(Q, "fro"))
                gamma = energy_before / max(q_energy, 1e-30)
                W_final = gamma * Q
                energy_after = float(np.linalg.norm(W_final, "fro"))
                energy_drift = abs(energy_after - energy_before) / max(energy_before, 1e-30)
                stiefel_metrics[name] = {
                    "stiefel_defect_inf_fp64": defect_inf,
                    "stiefel_defect_frob_fp64": defect_frob,
                    "frobenius_energy_before": energy_before,
                    "frobenius_energy_after": energy_after,
                    "frobenius_energy_rel_drift": energy_drift,
                }
                baked_tensors[name] = W_final
            else:
                baked_tensors[name] = W_merged
        else:
            baked_tensors[name] = W64

    max_defect_fp64 = max(
        (m["stiefel_defect_inf_fp64"] for m in stiefel_metrics.values()),
        default=0.0,
    )
    meta = {
        "format": "pt",
        "polydim_standard_export": "1.0",
        "custom_loader_required": "false",
        "trust_remote_code": "false",
        "stiefel_retraction": "polar_order4_fp64" if apply_stiefel_retraction else "none",
        "max_stiefel_defect_fp64": f"{max_defect_fp64:.3e}",
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    st_info = write_standard_safetensors(
        baked_tensors,
        out_path / "model.safetensors",
        metadata=meta,
        storage_dtype=storage_dtype,
    )
    (out_path / "config.json").write_text(
        json.dumps(clean_config, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    if tokenizer_config is not None:
        clean_tok = {k: v for k, v in tokenizer_config.items() if k not in FORBIDDEN_CUSTOM_LOADER_KEYS}
        (out_path / "tokenizer_config.json").write_text(
            json.dumps(clean_tok, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    audit = audit_safetensors_standard(out_path)
    cert = {
        "status": "CERTIFIED_STANDARD_SAFETENSORS" if audit["standard_compliant"] else "FAILED_AUDIT",
        "output_dir": str(out_path),
        "stripped_custom_keys": stripped_keys,
        "safetensors_file": st_info,
        "stiefel_metrics": stiefel_metrics,
        "max_stiefel_defect_fp64": max_defect_fp64,
        "audit": audit,
    }
    (out_path / "polydim_standard_cert.json").write_text(
        json.dumps(cert, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return cert


def audit_safetensors_standard(path: str | Path, max_tensors_to_scan: int = 2048) -> Dict[str, Any]:
    """
    Audita un archivo `.safetensors` o directorio de modelo Hugging Face para certificar
    que puede cargarse en CUALQUIER harness estándar sin cargadores personalizados
    (`trust_remote_code=False`, cero NaN/Inf, offsets exactos).
    """
    p = Path(path)
    violations: List[str] = []
    warnings: List[str] = []
    config_checked = False
    architectures: List[str] = []

    if p.is_dir():
        st_files = sorted(p.glob("*.safetensors"))
        if not st_files:
            violations.append(f"No se encontraron archivos *.safetensors en {p}")
        cfg_file = p / "config.json"
        if cfg_file.exists():
            config_checked = True
            try:
                cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
                for bad_k in FORBIDDEN_CUSTOM_LOADER_KEYS:
                    if bad_k in cfg:
                        violations.append(f"config.json contiene clave de cargador personalizado prohibida: '{bad_k}'")
                architectures = list(cfg.get("architectures") or [])
                if not architectures:
                    violations.append("config.json no declara 'architectures'.")
                else:
                    for arch in architectures:
                        if arch not in STANDARD_HF_ARCHITECTURES:
                            violations.append(f"Arquitectura no estándar '{arch}' (requeriría trust_remote_code=True).")
            except Exception as exc:
                violations.append(f"config.json inválido: {exc}")
        else:
            # Podría ser un directorio solo de adaptador PEFT
            if (p / "adapter_config.json").exists():
                violations.append(
                    "El directorio contiene solo un adaptador PEFT (adapter_config.json) sin pesos fusionados ni config.json estándar."
                )
            else:
                warnings.append("config.json ausente; auditoría realizada solo a nivel binario safetensors.")

        # Verificar ausencia de scripts Python de loader custom que rompen harnesses estrictos
        py_hooks = [f.name for f in p.glob("*.py")]
        if py_hooks:
            warnings.append(f"Archivos .py presentes en directorio de modelo (ignorados con trust_remote_code=False): {py_hooks}")
    elif p.is_file():
        st_files = [p]
    else:
        return {
            "standard_compliant": False,
            "trust_remote_code_required": True,
            "violations": [f"Ruta inexistente: {p}"],
            "warnings": [],
            "files_audited": 0,
            "tensor_count": 0,
            "nan_inf_tensors": 0,
        }

    total_tensors = 0
    nan_inf_tensors = 0
    scanned_tensors = 0
    dtypes_seen = set()

    for st_file in st_files:
        fsize = st_file.stat().st_size
        if fsize < 8:
            violations.append(f"{st_file.name}: archivo truncado (<8 bytes).")
            continue
        with open(st_file, "rb") as f:
            hdr_len = struct.unpack("<Q", f.read(8))[0]
            if hdr_len == 0 or hdr_len > 100 * 1024 * 1024 or 8 + hdr_len > fsize:
                violations.append(f"{st_file.name}: longitud de cabecera inválida ({hdr_len} vs size={fsize}).")
                continue
            try:
                header = json.loads(f.read(hdr_len).decode("utf-8"))
            except Exception as exc:
                violations.append(f"{st_file.name}: cabecera JSON corrupta: {exc}")
                continue
            if not isinstance(header, dict):
                violations.append(f"{st_file.name}: la cabecera safetensors debe ser un objeto JSON.")
                continue

            data_base = 8 + hdr_len
            data_size = fsize - data_base
            intervals: List[Tuple[int, int, str]] = []

            for tname, info in header.items():
                if tname == "__metadata__":
                    continue
                total_tensors += 1
                if not isinstance(info, dict):
                    violations.append(f"{st_file.name}:{tname}: entrada de tensor malformada.")
                    continue
                dtype_str = info.get("dtype")
                shape = info.get("shape")
                offsets = info.get("data_offsets")
                if dtype_str not in _SAFETENSORS_DTYPE_INFO:
                    violations.append(f"{st_file.name}:{tname}: dtype no estándar '{dtype_str}'.")
                    continue
                dtypes_seen.add(dtype_str)
                if not isinstance(shape, list) or not isinstance(offsets, list) or len(offsets) != 2:
                    violations.append(f"{st_file.name}:{tname}: shape/data_offsets inválidos.")
                    continue
                start, end = int(offsets[0]), int(offsets[1])
                np_dtype, itemsize = _SAFETENSORS_DTYPE_INFO[dtype_str]
                numel = 1
                for dim in shape:
                    numel *= int(dim)
                expected_bytes = numel * itemsize
                if start < 0 or end < start or end > data_size or (end - start) != expected_bytes:
                    violations.append(
                        f"{st_file.name}:{tname}: offsets [{start},{end}] inconsistentes con expected={expected_bytes}, data_size={data_size}."
                    )
                    continue
                intervals.append((start, end, tname))

                if scanned_tensors < max_tensors_to_scan and dtype_str in ("F64", "F32", "F16", "BF16") and expected_bytes > 0:
                    scanned_tensors += 1
                    f.seek(data_base + start)
                    raw = f.read(expected_bytes)
                    if dtype_str == "BF16":
                        arr = _bf16_bytes_to_fp32(raw, shape)
                    else:
                        arr = np.frombuffer(raw, dtype=np_dtype)
                    if not np.all(np.isfinite(arr)):
                        nan_inf_tensors += 1
                        violations.append(f"{st_file.name}:{tname}: contiene NaN o Inf.")

            # Verificar no-solapamiento de offsets
            intervals.sort(key=lambda x: x[0])
            for i in range(1, len(intervals)):
                if intervals[i][0] < intervals[i - 1][1]:
                    violations.append(
                        f"{st_file.name}: solapamiento binario entre '{intervals[i-1][2]}' y '{intervals[i][2]}'."
                    )

    return {
        "standard_compliant": len(violations) == 0 and total_tensors > 0,
        "trust_remote_code_required": False if (len(violations) == 0 and config_checked) else (not config_checked),
        "config_checked": config_checked,
        "architectures": architectures,
        "files_audited": len(st_files),
        "tensor_count": total_tensors,
        "scanned_tensors": scanned_tensors,
        "nan_inf_tensors": nan_inf_tensors,
        "dtypes": sorted(dtypes_seen),
        "violations": violations,
        "warnings": warnings,
    }


# ==============================================================================
# PARSER Y CERTIFICADOR BINARIO GGUF v2/v3 PURO (CERO DEPENDENCIAS EXTERNAS)
# ==============================================================================
_GGUF_MAGIC = b"GGUF"
_GGUF_TYPE_SCALAR = {
    0: ("<B", 1),   # UINT8
    1: ("<b", 1),   # INT8
    2: ("<H", 2),   # UINT16
    3: ("<h", 2),   # INT16
    4: ("<I", 4),   # UINT32
    5: ("<i", 4),   # INT32
    6: ("<f", 4),   # FLOAT32
    7: ("<?", 1),   # BOOL
    10: ("<Q", 8),  # UINT64
    11: ("<q", 8),  # INT64
    12: ("<d", 8),  # FLOAT64
}


def _read_exact(f, n: int) -> bytes:
    buf = f.read(n)
    if len(buf) != n:
        raise EOFError(f"GGUF truncado: esperados {n} bytes, leídos {len(buf)}.")
    return buf


def _gguf_read_string(f, max_len: int = 16 * 1024 * 1024) -> str:
    slen = struct.unpack("<Q", _read_exact(f, 8))[0]
    if slen > max_len:
        raise ValueError(f"Cadena GGUF sospechosamente grande: {slen} bytes.")
    return _read_exact(f, slen).decode("utf-8", errors="replace")


def _gguf_read_value(f, vtype: int) -> Any:
    if vtype in _GGUF_TYPE_SCALAR:
        fmt, sz = _GGUF_TYPE_SCALAR[vtype]
        return struct.unpack(fmt, _read_exact(f, sz))[0]
    if vtype == 8:  # STRING
        return _gguf_read_string(f)
    if vtype == 9:  # ARRAY
        elem_type, count = struct.unpack("<IQ", _read_exact(f, 12))
        if count > 5_000_000:
            raise ValueError(f"Array GGUF fuera de límite seguro: count={count}")
        if elem_type in _GGUF_TYPE_SCALAR:
            _, sz = _GGUF_TYPE_SCALAR[elem_type]
            # Saltar arrays grandes (p.ej. vocabulario de 150k scores) en O(1) seek
            if count > 256:
                f.seek(count * sz, os.SEEK_CUR)
                return f"<array[{count}] type={elem_type}>"
            return [_gguf_read_value(f, elem_type) for _ in range(count)]
        if elem_type == 8:
            if count > 256:
                for _ in range(count):
                    slen = struct.unpack("<Q", _read_exact(f, 8))[0]
                    f.seek(slen, os.SEEK_CUR)
                return f"<string_array[{count}]>"
            return [_gguf_read_string(f) for _ in range(count)]
        return [_gguf_read_value(f, elem_type) for _ in range(count)]
    raise ValueError(f"Tipo de metadato GGUF desconocido: {vtype}")


def write_minimal_gguf_v3(
    out_path: str | Path,
    architecture: str = "qwen2",
    model_name: str = "polydim-einsof-standard",
    chat_template: str = "{% for message in messages %}{{ message['role'] }}: {{ message['content'] }}\n{% endfor %}",
    tensors: Optional[Dict[str, np.ndarray]] = None,
) -> Path:
    """
    Genera un binario GGUF v3 sintácticamente válido (para pruebas deterministas y
    certificación de parsers/harnesses estándar).
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tensors = tensors or {"blk.0.attn_q.weight": np.eye(4, dtype="<f4")}

    kv_items: List[Tuple[str, int, Any]] = [
        ("general.architecture", 8, architecture),
        ("general.name", 8, model_name),
        ("general.file_type", 4, 0),
        (f"{architecture}.context_length", 4, 8192),
        (f"{architecture}.embedding_length", 4, 4),
        ("tokenizer.chat_template", 8, chat_template),
    ]

    def _pack_str(s: str) -> bytes:
        b = s.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    buf = bytearray()
    buf += _GGUF_MAGIC
    buf += struct.pack("<IQQ", 3, len(tensors), len(kv_items))
    for k, vtype, val in kv_items:
        buf += _pack_str(k)
        buf += struct.pack("<I", vtype)
        if vtype == 8:
            buf += _pack_str(str(val))
        elif vtype == 4:
            buf += struct.pack("<I", int(val))

    data_chunks: List[bytes] = []
    rel_offset = 0
    for name, arr in tensors.items():
        f32 = np.ascontiguousarray(arr, dtype="<f4")
        raw = f32.tobytes()
        buf += _pack_str(name)
        buf += struct.pack("<I", f32.ndim)
        for d in f32.shape:
            buf += struct.pack("<Q", int(d))
        buf += struct.pack("<IQ", 0, rel_offset)  # GGML_TYPE_F32 = 0
        data_chunks.append(raw)
        rel_offset += len(raw)

    # Alineación a 32 bytes estándar GGUF
    alignment = 32
    pad = (alignment - (len(buf) % alignment)) % alignment
    buf += b"\x00" * pad
    for c in data_chunks:
        buf += c

    out.write_bytes(bytes(buf))
    return out


def audit_gguf_standard(gguf_path: str | Path, require_chat_template: bool = True) -> Dict[str, Any]:
    """
    Audita un archivo `.gguf` real a nivel binario para verificar compatibilidad total
    con Ollama, llama.cpp, LM Studio y todos los harnesses estándar sin custom loader.
    """
    p = Path(gguf_path)
    violations: List[str] = []
    warnings: List[str] = []

    if not p.is_file():
        return {
            "standard_compliant": False,
            "custom_loader_required": True,
            "violations": [f"Archivo GGUF inexistente: {p}"],
            "warnings": [],
        }

    meta: Dict[str, Any] = {}
    version = None
    tensor_count = 0
    kv_count = 0
    try:
        with open(p, "rb") as f:
            magic = _read_exact(f, 4)
            if magic != _GGUF_MAGIC:
                violations.append(f"Magic inválido: {magic!r} (esperado b'GGUF').")
                return {
                    "standard_compliant": False,
                    "custom_loader_required": True,
                    "violations": violations,
                    "warnings": warnings,
                }
            version, tensor_count, kv_count = struct.unpack("<IQQ", _read_exact(f, 20))
            if version not in (2, 3):
                violations.append(f"Versión GGUF no estándar: {version} (soportadas: 2, 3).")
            if tensor_count == 0:
                violations.append("El archivo GGUF declara 0 tensores.")
            if kv_count > 100_000:
                violations.append(f"Cantidad de metadatos GGUF anormal: {kv_count}.")
            else:
                for _ in range(kv_count):
                    key = _gguf_read_string(f)
                    vtype = struct.unpack("<I", _read_exact(f, 4))[0]
                    val = _gguf_read_value(f, vtype)
                    if key in (
                        "general.architecture",
                        "general.name",
                        "general.file_type",
                        "general.quantization_version",
                        "tokenizer.ggml.model",
                        "tokenizer.chat_template",
                    ) or key.endswith(".context_length") or key.endswith(".embedding_length"):
                        meta[key] = val
    except Exception as exc:
        violations.append(f"Error parseando binario GGUF: {exc}")

    arch = str(meta.get("general.architecture", "")).strip().lower()
    if not arch:
        violations.append("Falta metadato obligatorio 'general.architecture'.")
    elif arch not in STANDARD_GGUF_ARCHITECTURES:
        violations.append(
            f"Arquitectura GGUF '{arch}' no está en el conjunto estándar llama.cpp/Ollama (rompería harnesses estándar)."
        )

    has_chat_template = bool(str(meta.get("tokenizer.chat_template", "")).strip())
    if require_chat_template and not has_chat_template:
        violations.append(
            "Falta 'tokenizer.chat_template' en metadatos GGUF (Claude Code, Codex, Cline y OpenCode requieren chat_template estándar)."
        )

    return {
        "standard_compliant": len(violations) == 0,
        "custom_loader_required": False if len(violations) == 0 else True,
        "path": str(p),
        "size_bytes": p.stat().st_size,
        "gguf_version": version,
        "tensor_count": tensor_count,
        "kv_count": kv_count,
        "architecture": arch,
        "model_name": meta.get("general.name", ""),
        "has_chat_template": has_chat_template,
        "metadata_summary": {k: (v[:120] + "..." if isinstance(v, str) and len(v) > 120 else v) for k, v in meta.items()},
        "violations": violations,
        "warnings": warnings,
    }


def generate_ollama_modelfile(
    gguf_or_hf_ref: str,
    system_prompt: Optional[str] = None,
    num_ctx: int = 8192,
    temperature: float = 0.2,
) -> str:
    """Genera un Modelfile 100% estándar para Ollama (cero cargador personalizado)."""
    sys_txt = system_prompt or (
        "You are a POLYDIM-Einsof sovereign assistant running on standard weights. "
        "Provide concise, mathematically verified answers and clean executable code."
    )
    return (
        f"FROM {gguf_or_hf_ref}\n"
        f"PARAMETER num_ctx {int(num_ctx)}\n"
        f"PARAMETER temperature {float(temperature)}\n"
        f'SYSTEM """{sys_txt}"""\n'
    )


def read_safetensors_dict(path: str | Path) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """
    Lee un archivo `.safetensors` estándar en memoria sin requerir `torch` ni `safetensors` pip.
    Soporta F64, F32, F16, BF16 y tipos enteros estándar.
    """
    p = Path(path)
    tensors: Dict[str, np.ndarray] = {}
    with open(p, "rb") as f:
        hdr_len = struct.unpack("<Q", _read_exact(f, 8))[0]
        header = json.loads(_read_exact(f, hdr_len).decode("utf-8"))
        data_base = 8 + hdr_len
        for name, info in header.items():
            if name == "__metadata__":
                continue
            dtype_str = info["dtype"]
            shape = [int(x) for x in info["shape"]]
            start, end = int(info["data_offsets"][0]), int(info["data_offsets"][1])
            np_dtype, _ = _SAFETENSORS_DTYPE_INFO[dtype_str]
            f.seek(data_base + start)
            raw = _read_exact(f, end - start)
            if dtype_str == "BF16":
                tensors[name] = _bf16_bytes_to_fp32(raw, shape)
            else:
                tensors[name] = np.frombuffer(raw, dtype=np_dtype).reshape(shape).copy()
    return tensors, dict(header.get("__metadata__") or {})


def merge_peft_safetensors_dir(
    base_dir: str | Path,
    adapter_dir: str | Path,
    out_dir: str | Path,
    apply_stiefel_retraction: bool = True,
    storage_dtype: str = "F32",
) -> Dict[str, Any]:
    """
    Fusiona un directorio base Hugging Face (`config.json` + `*.safetensors`) con un
    directorio de adaptador PEFT (`adapter_config.json` + `adapter_model.safetensors`)
    en un modelo `safetensors` 100% estándar (`trust_remote_code=False`, cero custom loader).
    """
    bdir = Path(base_dir)
    adir = Path(adapter_dir)
    base_cfg = json.loads((bdir / "config.json").read_text(encoding="utf-8"))
    acfg = json.loads((adir / "adapter_config.json").read_text(encoding="utf-8"))
    alpha = float(acfg.get("lora_alpha", 16.0))
    r = int(acfg.get("r", 8))

    base_weights: Dict[str, np.ndarray] = {}
    for st_file in sorted(bdir.glob("*.safetensors")):
        chunk, _ = read_safetensors_dict(st_file)
        base_weights.update(chunk)

    adapter_file = adir / "adapter_model.safetensors"
    if not adapter_file.exists():
        adapter_file = adir / "adapter_weights.safetensors"
    adapter_tensors, _ = read_safetensors_dict(adapter_file)

    # Agrupar pares lora_A / lora_B normalizando prefijo "base_model.model."
    pairs: Dict[str, Dict[str, np.ndarray]] = {}
    for k, arr in adapter_tensors.items():
        clean_k = k[len("base_model.model."):] if k.startswith("base_model.model.") else k
        if ".lora_A." in clean_k:
            prefix = clean_k.split(".lora_A.")[0]
            pairs.setdefault(prefix, {})["A"] = arr
        elif ".lora_B." in clean_k:
            prefix = clean_k.split(".lora_B.")[0]
            pairs.setdefault(prefix, {})["B"] = arr

    lora_adapters: Dict[str, Tuple[np.ndarray, np.ndarray, float, int]] = {}
    for prefix, ab in pairs.items():
        if "A" not in ab or "B" not in ab:
            continue
        for cand in (f"{prefix}.weight", f"model.{prefix}.weight"):
            if cand in base_weights:
                lora_adapters[cand] = (ab["A"], ab["B"], alpha, r)
                break

    tok_cfg = None
    for tok_src in (adir / "tokenizer_config.json", bdir / "tokenizer_config.json"):
        if tok_src.exists():
            tok_cfg = json.loads(tok_src.read_text(encoding="utf-8"))
            break

    return bake_stiefel_safetensors(
        base_weights=base_weights,
        lora_adapters=lora_adapters,
        out_dir=out_dir,
        base_config=base_cfg,
        apply_stiefel_retraction=apply_stiefel_retraction,
        storage_dtype=storage_dtype,
        tokenizer_config=tok_cfg,
    )
