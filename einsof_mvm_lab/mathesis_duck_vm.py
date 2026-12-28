#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mathesis_duck_vm.py — Intérprete Duck-Typed en Tiempo Real de Mathesis (.mth)
=============================================================================
Ejecuta programas Mathesis (.mth) y operandos polimórficos SIN compilación AOT
(sin .exe/.elf en disco), manejado directamente en RAM por un MVM sobre el IR
validado de `mthc`.

Invariantes duras (/redteam ALADIN 2026-12-09):
  - Coerción canónica estricta en frontera: rechaza bool, None, claves no-str,
    enteros fuera de rango exacto seguro (|n| > 2^53 - 1), NaN/Inf, arrays ragged,
    profundidad > MAX_JSON_DEPTH, hojas > MAX_LEAVES, strings > MAX_STR_BYTES.
  - Separación estricta entre `NumericLeaves` (path-salted, proyectadas a St(k, D))
    y `LabelSideband` (strings normalizados NFKC y resumidos fuera del vector numérico;
    jamás contaminan la geometría Stiefel ni enmascaran payloads sin números).
  - Cero aliasing y cero resize silencioso: registros copiados por valor; cualquier
    discrepancia de shape (D, k) falla cerrado (DuckVmRuntimeError).
  - Semilla determinista BLAKE2s de 128 bits con prefijos de longitud (sin colisión ':').
  - `halt_reached` exige ejecución real de `HALT_EQUILIBRIUM` (no escaneo léxico).
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

import mthc
from einsof_mvm_lab.everyday_mvms import safe_polar_project_fp64


MAX_DIM_D = 4096
MAX_RANK_K = 64
MAX_STEPS = 256
MAX_TRACE_ENTRIES = 256
MAX_JSON_DEPTH = 16
MAX_LEAVES = 4096
MAX_STR_BYTES = 8192
MAX_SOURCE_BYTES = 128_000
MAX_EXACT_FP64_INT = (1 << 53) - 1
MAX_PARAM_ABS = 1e6
MAX_TOTAL_REG_ELEMENTS = 1 << 22  # 4M FP64 elements (~32 MB global cap across all VM registers)

# Whitelist explícita sincronizada con el despachador real de MathesisDuckVM.eval_mth.
# Evita aceptar opcodes declarados en mthc.STIEFEL_ADMISSIBLE_OPCODES pero no implementados en RAM.
_VM_DISPATCH_OPS = frozenset(
    {
        "RETRACT_STIEFEL",
        "RETRACT_STIEFEL_MAT",
        "SYMPLECTIC_COVARIANT_UK",
        "COLLAPSE_MMIO",
        "COLLAPSE_1D_MMIO",
        "ROT_SYMPLECTIC_UK",
        "ROT_LIE_SO",
        "EXP_SE3",
        "SYMPLECTIC_STEP",
        "DIALECTIC_LYAPUNOV",
        "LOGIC_JOIN_SPAN",
        "LOGIC_ORTHO_NOT",
        "LOGIC_MEET_PROJ",
        "TANGENT_PROJECTION",
        "PROJECT_GRASSMANN",
        "LOGIC_SASAKI_IMPL",
        "LOGIC_FALSUM_GATE",
        "ASSERT_STIEFEL",
        "NEUMAIER_REDUCE",
        "REQUIRES",
        "ENSURES",
        "HALT_EQUILIBRIUM",
    }
)


class _StructuredDuckVmErrorMixin:
    def __init__(
        self,
        message: str,
        *,
        code: str = "DUCKVM_ERROR",
        line: Optional[int] = None,
        opcode: Optional[str] = None,
        expected_type: Optional[str] = None,
        repair_hint: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.details: Dict[str, Any] = {
            "code": code,
            "message": str(message),
            "line": line,
            "opcode": opcode,
            "expected_type": expected_type,
            "repair_hint": repair_hint,
        }

    def to_json(self) -> str:
        return json.dumps(self.details, ensure_ascii=False)


class DuckVmTypeError(_StructuredDuckVmErrorMixin, TypeError):
    """Error de coerción estructural fail-closed en MathesisDuckVM."""


class DuckVmRuntimeError(_StructuredDuckVmErrorMixin, RuntimeError):
    """Error de ejecución en tiempo real (límite de pasos, shape, rango o Stiefel)."""


class DuckVmPreemptedError(DuckVmRuntimeError):
    """Ejecución interrumpida atómicamente en vuelo por PMTP_PREEMPT_ABORT_BIT o freno físico."""


@dataclass(frozen=True)
class ExtractedDuckFeatures:
    numeric_leaves: Tuple[Tuple[str, float], ...]
    label_sideband: Tuple[Tuple[str, str], ...]


@dataclass
class DuckVmReceipt:
    status: str
    mode: str
    opcodes_executed: int
    halt_reached: bool
    max_stiefel_defect: float
    neumaier_checksum: float
    register_shapes: Dict[str, Tuple[int, int]]
    falsum_triggered: bool
    latency_ms: float
    label_sideband_count: int = 0
    trace: List[Dict[str, Any]] = field(default_factory=list)


def _exact_sum(arr: np.ndarray) -> float:
    return math.fsum(np.asarray(arr, dtype=np.float64).ravel().tolist())


def _validate_bounds_dk(d: int, k: int, ctx: str = "DuckVM") -> Tuple[int, int]:
    if isinstance(d, bool) or isinstance(k, bool) or not isinstance(d, int) or not isinstance(k, int):
        raise DuckVmTypeError(f"{ctx}: D and K must be strict integers")
    if d < 1 or k < 1 or k > d or d > MAX_DIM_D or k > MAX_RANK_K:
        raise DuckVmRuntimeError(f"{ctx}: invalid manifold bounds D={d}, K={k}")
    return d, k


def _canon_float(x: Any, ctx: str = "scalar") -> float:
    if isinstance(x, bool):
        raise DuckVmTypeError(f"Boolean rejected in {ctx} coercion")
    if isinstance(x, (int, np.integer)):
        iv = int(x)
        if abs(iv) > MAX_EXACT_FP64_INT:
            raise DuckVmTypeError(f"Integer in {ctx} exceeds exact safe IEEE-754 FP64 range (|n| > 2^53 - 1)")
        return 0.0 if iv == 0 else float(iv)
    if isinstance(x, (float, np.floating)):
        val = float(x)
        if not math.isfinite(val):
            raise DuckVmTypeError(
                f"Non-finite scalar (NaN/Inf) in {ctx} rejected fail-closed",
                code="NON_FINITE_SCALAR",
                expected_type="finite IEEE-754 float",
            )
        return 0.0 if val == 0.0 else val
    raise DuckVmTypeError(f"Unsupported scalar type in {ctx}: {type(x).__name__}")


def _validate_opcode_float(raw: Any, name: str, max_abs: float = MAX_PARAM_ABS) -> float:
    if isinstance(raw, bool):
        raise DuckVmRuntimeError(f"Boolean rejected for opcode parameter {name}")
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise DuckVmRuntimeError(f"Invalid float for opcode parameter {name}: {raw!r}") from exc
    if not math.isfinite(val) or abs(val) > max_abs:
        raise DuckVmRuntimeError(f"Out-of-range or non-finite parameter {name}={val!r}")
    return 0.0 if val == 0.0 else val


def _length_prefixed_seed(*parts: Any, digest_size: int = 16) -> int:
    """Semilla BLAKE2s de 128 bits con prefijo de longitud inyectivo (sin colisión por ':')."""
    h = hashlib.blake2s(digest_size=digest_size)
    for part in parts:
        b = str(part).encode("utf-8")
        h.update(len(b).to_bytes(4, "little"))
        h.update(b)
    return int.from_bytes(h.digest(), "little")


def extract_typed_features(obj: Any) -> ExtractedDuckFeatures:
    """
    Extrae hojas numéricas con su ruta estructural canónica (`$.a.b[0]`) y separa
    cadenas en `label_sideband` (NFKC + límite de bytes) sin mezclarlas con números.
    Rechaza `None`, `bool`, claves no-`str`, enteros > 2^53 - 1 y contenedores profundos.
    """
    numeric_out: List[Tuple[str, float]] = []
    sideband_out: List[Tuple[str, str]] = []
    visited_nodes = 0

    def _walk(cur: Any, path: str, depth: int) -> None:
        nonlocal visited_nodes
        if depth > MAX_JSON_DEPTH:
            raise DuckVmTypeError(f"JSON/container depth exceeded limit {MAX_JSON_DEPTH}")
        visited_nodes += 1
        if visited_nodes > MAX_LEAVES:
            raise DuckVmTypeError(f"Container node count exceeded limit {MAX_LEAVES}")

        if cur is None or isinstance(cur, bool):
            raise DuckVmTypeError(f"Disallowed value {type(cur).__name__} at '{path}'")
        if isinstance(cur, (int, float, np.integer, np.floating)):
            numeric_out.append((path, _canon_float(cur, ctx=path)))
            return
        if isinstance(cur, str):
            raw_b = cur.encode("utf-8")
            if len(raw_b) > MAX_STR_BYTES:
                raise DuckVmTypeError(f"String at '{path}' exceeds {MAX_STR_BYTES} byte limit")
            norm_s = unicodedata.normalize("NFKC", cur)
            dig = hashlib.blake2s(f"{len(path)}:{path}|{norm_s}".encode("utf-8"), digest_size=8).hexdigest()
            sideband_out.append((path, dig))
            return
        if isinstance(cur, dict):
            if not cur:
                raise DuckVmTypeError(f"Empty dict at '{path}' rejected fail-closed")
            norm_map: Dict[str, Tuple[str, Any]] = {}
            for k in cur.keys():
                if not isinstance(k, str):
                    raise DuckVmTypeError(f"Non-string dict key {type(k).__name__} at '{path}' rejected")
                norm_k = unicodedata.normalize("NFKC", k)
                if norm_k in norm_map:
                    raise DuckVmTypeError(
                        f"Duplicate dict key after NFKC normalization at '{path}': {k!r} vs {norm_map[norm_k][0]!r}"
                    )
                norm_map[norm_k] = (k, cur[k])
            for norm_k in sorted(norm_map.keys()):
                esc_k = (
                    norm_k.replace("\\", "\\\\")
                    .replace(".", "\\.")
                    .replace("[", "\\[")
                    .replace("]", "\\]")
                    .replace("|", "\\|")
                )
                _walk(norm_map[norm_k][1], f"{path}.{esc_k}", depth + 1)
            return
        if isinstance(cur, (list, tuple)):
            if not cur:
                raise DuckVmTypeError(f"Empty sequence at '{path}' rejected fail-closed")
            for idx, item in enumerate(cur):
                _walk(item, f"{path}[{idx}]", depth + 1)
            return
        raise DuckVmTypeError(f"Unsupported operand type at '{path}': {type(cur).__name__}")

    _walk(obj, "$", 0)
    return ExtractedDuckFeatures(
        numeric_leaves=tuple(numeric_out),
        label_sideband=tuple(sideband_out),
    )


def duck_coerce_to_stiefel(
    operand: Any,
    dim_d: int = 64,
    rank_k: int = 4,
    seed_salt: str = "duck_vm",
) -> Tuple[np.ndarray, float]:
    """
    Coerción geométrica tipada en frontera hacia St(k, D):
      - ndarray 1D/2D numérico finito y de rango completo -> proyección polar directa.
      - matriz 2D rectangular explícita (sin ragged, sin bool/str) -> proyección polar directa.
      - escalar canónico o estructura JSON con hojas numéricas -> proyección determinista
        sensible a ruta (`path`) usando exclusivamente `numeric_leaves`.
    """
    dim_d, rank_k = _validate_bounds_dk(dim_d, rank_k, ctx="duck_coerce_to_stiefel")

    if isinstance(operand, bool) or operand is None:
        raise DuckVmTypeError("Boolean/None rejected by strict manifold duck-typing")

    if isinstance(operand, np.ndarray):
        if operand.dtype == np.bool_ or operand.dtype.kind not in ("f", "i", "u"):
            raise DuckVmTypeError(f"Unsupported ndarray dtype {operand.dtype}")
        if operand.dtype.kind in ("i", "u") and operand.size > 0:
            if int(np.max(np.abs(operand.astype(np.object_)))) > MAX_EXACT_FP64_INT:
                raise DuckVmTypeError("Integer ndarray element exceeds exact safe FP64 range (2^53 - 1)")
        arr = np.asarray(operand, dtype=np.float64).copy()
        if arr.ndim == 1:
            arr = arr[:, None]
        if arr.ndim != 2:
            raise DuckVmTypeError(f"Expected 1D/2D ndarray, got ndim={arr.ndim}")
        if arr.shape[0] > MAX_DIM_D or arr.shape[1] > MAX_RANK_K:
            raise DuckVmRuntimeError(f"Array shape {arr.shape} exceeds VM safety limits")
        if arr.shape != (dim_d, rank_k):
            raise DuckVmTypeError(
                f"Explicit ndarray shape {arr.shape} does not match target manifold ({dim_d}, {rank_k})"
            )
        return safe_polar_project_fp64(arr)

    if isinstance(operand, (int, float, np.integer, np.floating)):
        val = _canon_float(operand, ctx="scalar_operand")
        if abs(val) > MAX_PARAM_ABS:
            raise DuckVmTypeError(
                f"Scalar operand magnitude {abs(val):.3e} exceeds MAX_PARAM_ABS={MAX_PARAM_ABS:.1e}",
                code="SCALAR_OUT_OF_RANGE",
                expected_type=f"finite float with |x| <= {MAX_PARAM_ABS:.1e}",
            )
        seed = _length_prefixed_seed("duck_scalar_v2", seed_salt, f"{val:.17g}", dim_d, rank_k)
        rng = np.random.default_rng(seed)
        raw = rng.standard_normal((dim_d, rank_k))
        raw[0, 0] += val
        return safe_polar_project_fp64(raw)

    if isinstance(operand, list) and operand and any(isinstance(row, (list, tuple)) for row in operand):
        if not all(isinstance(row, list) for row in operand):
            raise DuckVmTypeError("Mixed 1D/2D ragged list rejected fail-closed")
        lengths = {len(row) for row in operand}
        if len(lengths) != 1 or 0 in lengths:
            raise DuckVmTypeError("Ragged or empty 2D list rejected fail-closed")
        # Si coincide exactamente con (dim_d, rank_k), validar celdas y proyectar directo sin ruido sintético
        n_rows = len(operand)
        n_cols = next(iter(lengths))
        for r_idx, row in enumerate(operand):
            for c_idx, cell in enumerate(row):
                _canon_float(cell, ctx=f"$[{r_idx}][{c_idx}]")
        if (n_rows, n_cols) == (dim_d, rank_k):
            arr = np.asarray(operand, dtype=np.float64)
            return safe_polar_project_fp64(arr)

    feats = extract_typed_features(operand)
    if not feats.numeric_leaves:
        raise DuckVmTypeError("No numeric features extracted from duck operand (categorical-only rejected)")

    # Semilla derivada únicamente de la estructura de rutas numéricas + seed_salt (jamás de strings de etiqueta)
    path_signature = "|".join(p for p, _ in feats.numeric_leaves)
    seed = _length_prefixed_seed("duck_struct_v2", seed_salt, len(feats.numeric_leaves), path_signature, dim_d, rank_k)
    rng = np.random.default_rng(seed)
    base = 1e-3 * rng.standard_normal((dim_d, rank_k))
    for i, (path_str, val) in enumerate(feats.numeric_leaves):
        p_seed = _length_prefixed_seed("path_slot", path_str, i)
        row = p_seed % dim_d
        col = (p_seed >> 16) % rank_k
        sign = 1.0 if ((p_seed >> 32) & 1) == 0 else -1.0
        # Monotonic, unsaturated bijection on nonzero floats (prevents 0.0/0.5, 101/7.6576, 2000/1e9 collisions)
        if val == 0.0:
            scaled = 0.0
        elif abs(val) < 1e-12:
            # Preserve distinction for IEEE-754 subnormals / ultra-tiny magnitudes without underflowing into 0.0
            scaled = math.copysign(0.05 + 1e-3 * ((_length_prefixed_seed("tiny_fp64", path_str, f"{val:.17e}") % 1000) + 1), val)
        else:
            scaled = math.asinh(val) * 0.5
        base[row, col] += sign * scaled
    return safe_polar_project_fp64(base)


class MathesisDuckVM:
    """
    Máquina Virtual Intérprete en tiempo real para código Mathesis (.mth)
    manejada por MVMs sin necesidad de compilar binarios PE32+/ELF64.
    """

    def __init__(
        self,
        max_steps: int = MAX_STEPS,
        session_salt: str = "mathesis_duck_v2",
        max_wall_seconds: float = 10.0,
    ) -> None:
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1 or max_steps > 4096:
            raise DuckVmTypeError(f"Invalid max_steps={max_steps!r}")
        if (
            isinstance(max_wall_seconds, bool)
            or not isinstance(max_wall_seconds, (int, float))
            or not math.isfinite(float(max_wall_seconds))
            or float(max_wall_seconds) <= 0.0
            or float(max_wall_seconds) > 60.0
        ):
            raise DuckVmTypeError(f"Invalid max_wall_seconds={max_wall_seconds!r}")
        self.max_steps = max_steps
        self.session_salt = str(session_salt)
        self.max_wall_seconds = float(max_wall_seconds)

    @staticmethod
    def _reg_key(val: Any) -> str:
        if isinstance(val, bool):
            raise DuckVmTypeError("Boolean register key rejected")
        if isinstance(val, int):
            if val < 0:
                raise DuckVmTypeError(f"Negative register index rejected: {val}")
            return hex(val)
        s = unicodedata.normalize("NFKC", str(val).strip()).lower()
        if not s or len(s) > 64:
            raise DuckVmTypeError("Invalid or oversized register key")
        if s.startswith("0x"):
            try:
                return hex(int(s, 16))
            except ValueError as exc:
                raise DuckVmTypeError(f"Malformed hex register key: {val!r}") from exc
        if s.isascii() and s.isdigit():
            return hex(int(s, 10))
        return s

    def _deterministic_mat(self, key: str, d: int, k: int) -> np.ndarray:
        d, k = _validate_bounds_dk(d, k, ctx="_deterministic_mat")
        seed = _length_prefixed_seed("mathesis_reg_init_v2", self.session_salt, key, d, k)
        rng = np.random.default_rng(seed)
        q, _ = safe_polar_project_fp64(rng.standard_normal((d, k)))
        return q

    def _get_or_init_reg(
        self,
        regs: Dict[str, np.ndarray],
        key: str,
        d: int,
        k: int,
        init_flag: int = 1,
    ) -> np.ndarray:
        d, k = _validate_bounds_dk(d, k, ctx=f"register[{key}]")
        if key in regs:
            mat = regs[key]
            if mat.shape != (d, k):
                raise DuckVmRuntimeError(
                    f"Register {key} shape mismatch: bound {mat.shape} != requested {(d, k)} (silent resize forbidden)"
                )
            return mat.copy()
        if init_flag == 0:
            raise DuckVmRuntimeError(f"Unbound slab register {key} with INIT=0")
        mat = self._deterministic_mat(key, d, k)
        regs[key] = mat.copy()
        return mat.copy()

    def eval_mth(
        self,
        source: str,
        initial_slabs: Optional[Dict[Any, Any]] = None,
        default_d: int = 64,
        default_k: int = 4,
        required_output_reg: Optional[str] = None,
        control_bus: Optional[Any] = None,
        control_slab_id: Optional[int] = None,
        steer_callback: Optional[Any] = None,
        max_wall_seconds: Optional[float] = None,
    ) -> Tuple[Dict[str, np.ndarray], DuckVmReceipt]:
        t0 = time.perf_counter()
        if max_wall_seconds is None:
            wall_limit = self.max_wall_seconds
        else:
            if (
                isinstance(max_wall_seconds, bool)
                or not isinstance(max_wall_seconds, (int, float))
                or not math.isfinite(float(max_wall_seconds))
                or float(max_wall_seconds) <= 0.0
                or float(max_wall_seconds) > 60.0
            ):
                raise DuckVmTypeError(f"Invalid max_wall_seconds={max_wall_seconds!r}")
            wall_limit = float(max_wall_seconds)
        deadline = time.monotonic() + wall_limit
        _validate_bounds_dk(default_d, default_k, ctx="eval_mth(defaults)")
        if not isinstance(source, str):
            raise DuckVmTypeError("Mathesis source must be a UTF-8 string")
        src_bytes = len(source.encode("utf-8"))
        if src_bytes == 0 or src_bytes > MAX_SOURCE_BYTES:
            raise DuckVmRuntimeError(f"Mathesis source byte size {src_bytes} out of bounds (1..{MAX_SOURCE_BYTES})")
        if not source.strip():
            raise DuckVmRuntimeError("Empty/whitespace Mathesis source passed to MathesisDuckVM")

        tokens = mthc.Lexer(source, "<duck_vm>").tokenize()
        ast = mthc.Parser(tokens, "<duck_vm>").parse_program()
        # Cotas de seguridad y opcodes admisibles compartidos con mthc (mithril),
        # preservando flexibilidad copy-on-write y D impar en RAM (bambú).
        for idx_op, stmt in enumerate(ast.children):
            op_chk = str(stmt.attrs.get("opcode", stmt.value)).upper()
            if (
                op_chk not in mthc.STIEFEL_ADMISSIBLE_OPCODES
                and op_chk not in ("REQUIRES", "ENSURES")
            ) or op_chk not in _VM_DISPATCH_OPS:
                raise DuckVmRuntimeError(
                    f"Unsupported Mathesis opcode in DuckVM: {op_chk}",
                    code="UNSUPPORTED_OPCODE",
                    line=getattr(stmt, "line", None),
                    opcode=op_chk,
                    expected_type="STIEFEL_ADMISSIBLE_OPCODE",
                    repair_hint="Use an opcode listed in MATHESIS_ISA_CONFORMITY.md (e.g., RETRACT_STIEFEL, ROT_LIE_SO, SYMPLECTIC_COVARIANT_UK, HALT_EQUILIBRIUM).",
                )
            for reg_attr in ("SLAB", "DEST", "A", "B"):
                if reg_attr in stmt.attrs:
                    sid_chk = int(stmt.attrs[reg_attr])
                    if sid_chk < 0 or sid_chk > 0xFFFF:
                        raise DuckVmRuntimeError(f"StaticBoundsError inst {idx_op}: {reg_attr}=0x{sid_chk:X} out of [0x0, 0xFFFF]")
            if op_chk not in ("REQUIRES", "ENSURES"):
                d_chk = int(stmt.attrs.get("D", default_d))
                k_chk = int(stmt.attrs.get("K", default_k))
                _validate_bounds_dk(d_chk, k_chk, ctx=f"StaticBounds inst {idx_op} ({op_chk})")
                if 64 + d_chk * k_chk * 8 > mthc.MAX_SLAB_PAYLOAD_BYTES:
                    raise DuckVmRuntimeError(f"StaticBoundsError inst {idx_op}: payload exceeds MAX_SLAB_PAYLOAD_BYTES")
        halt_lines = [
            tok.line
            for idx, tok in enumerate(tokens)
            if tok.type == mthc.TokenType.KEYWORD
            and str(tok.value).upper() == "HALT_EQUILIBRIUM"
            and (idx == 0 or tokens[idx - 1].type != mthc.TokenType.EQUALS)
        ]

        regs: Dict[str, np.ndarray] = {}
        written_regs: set[str] = set()
        total_elements = 0
        max_defect = 0.0
        sideband_count = 0

        def _check_budget_and_store(rkey: str, mat_in: np.ndarray, *, mark_written: bool) -> None:
            nonlocal total_elements
            prev_elems = regs[rkey].size if rkey in regs else 0
            new_total = total_elements - prev_elems + mat_in.size
            if new_total > MAX_TOTAL_REG_ELEMENTS:
                raise DuckVmRuntimeError(
                    f"Global register memory budget exceeded: {new_total} > {MAX_TOTAL_REG_ELEMENTS} FP64 elements",
                    code="MEMORY_BUDGET_EXCEEDED",
                )
            regs[rkey] = mat_in.copy()
            total_elements = new_total
            if mark_written:
                written_regs.add(rkey)

        if initial_slabs:
            if not isinstance(initial_slabs, dict) or len(initial_slabs) > 64:
                raise DuckVmTypeError("initial_slabs must be a dict with <= 64 entries")
            for rk, rv in initial_slabs.items():
                key = self._reg_key(rk)
                if key in regs:
                    raise DuckVmTypeError(f"Duplicate canonical register key in initial_slabs: {rk!r} -> {key}")
                if isinstance(rv, (dict, list, tuple)):
                    sideband_count += len(extract_typed_features(rv).label_sideband)
                mat, defect = duck_coerce_to_stiefel(
                    rv, dim_d=default_d, rank_k=default_k, seed_salt=f"{self.session_salt}:init:{key}"
                )
                _check_budget_and_store(key, mat, mark_written=False)
                max_defect = max(max_defect, defect)

        ops = list(ast.children)
        if not any(str(n.value).upper() == "HALT_EQUILIBRIUM" for n in ops):
            for tok in tokens:
                if tok.type == mthc.TokenType.KEYWORD and str(tok.value).upper() == "HALT_EQUILIBRIUM":
                    ops.append(
                        mthc.ASTNode(
                            mthc.ASTNodeType.OPCODE_STMT,
                            "HALT_EQUILIBRIUM",
                            attrs={"opcode": "HALT_EQUILIBRIUM"},
                            line=tok.line,
                        )
                    )
            ops.sort(key=lambda n: (n.line, getattr(n, "col", 0)))
        if len(ops) == 0:
            raise DuckVmRuntimeError("Mathesis AST contains zero executable instructions")
        if len(ops) > self.max_steps:
            raise DuckVmRuntimeError(f"Program step count {len(ops)} exceeds max_steps={self.max_steps}")

        trace: List[Dict[str, Any]] = []
        falsum_triggered = False
        executed = 0
        halt_reached = False
        active_requires: Dict[str, List[Dict[str, Any]]] = {}
        pending_ensures: List[Dict[str, Any]] = []

        referenced_exec_slabs: set[str] = set()
        has_non_contract_exec_op = False
        for n_ref in ops:
            op_ref = str(n_ref.value).upper()
            if op_ref in ("REQUIRES", "ENSURES"):
                continue
            if op_ref != "HALT_EQUILIBRIUM":
                has_non_contract_exec_op = True
            for r_attr in ("DEST", "A", "B"):
                if r_attr in n_ref.attrs:
                    referenced_exec_slabs.add(self._reg_key(n_ref.attrs[r_attr]))
            if not any(r_attr in n_ref.attrs for r_attr in ("DEST", "A", "B")) and op_ref != "HALT_EQUILIBRIUM":
                referenced_exec_slabs.add(self._reg_key("0x0"))

        def _verify_requires_pure(rkey: str, mat_view: np.ndarray, line_no: Optional[int]) -> None:
            reqs = active_requires.get(rkey)
            if not reqs:
                return
            is_fin = bool(np.all(np.isfinite(mat_view)))
            payload_b = 64 + int(mat_view.nbytes)
            rank_val: Optional[int] = None
            for rq in reqs:
                if rq["finite"] == 1 and not is_fin:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (REQUIRES): SLAB {rkey} contains non-finite values",
                        code="CONTRACT_VIOLATION",
                        line=line_no,
                        opcode="REQUIRES",
                    )
                if payload_b > rq["max_bytes"]:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (REQUIRES): SLAB {rkey} uses {payload_b} B > MAX_BYTES={rq['max_bytes']}",
                        code="CONTRACT_VIOLATION",
                        line=line_no,
                        opcode="REQUIRES",
                    )
                if rank_val is None:
                    rank_val = int(np.linalg.matrix_rank(mat_view))
                if rank_val < rq["min_rank"]:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (REQUIRES): SLAB {rkey} rank={rank_val} < MIN_RANK={rq['min_rank']}",
                        code="CONTRACT_VIOLATION",
                        line=line_no,
                        opcode="REQUIRES",
                    )

        first_halt_line = min(halt_lines) if halt_lines else None

        for node in ops:
            if time.monotonic() > deadline:
                raise DuckVmRuntimeError(
                    f"Wall-clock execution limit exceeded ({wall_limit:.3f}s) before step {executed + 1} ({node.value})",
                    code="WALL_TIMEOUT",
                    line=node.line,
                    opcode=str(node.value).upper(),
                )
            if control_bus is not None and control_slab_id is not None:
                preempt_sig, steer_sig, destroy_sig = control_bus.poll_control_signals(control_slab_id)
                if preempt_sig or destroy_sig:
                    raise DuckVmPreemptedError(
                        f"Execution preempted mid-flight before step {executed + 1} ({node.value})",
                        code="PREEMPT_ABORT",
                        line=node.line,
                        opcode=str(node.value).upper(),
                    )
                if steer_sig:
                    control_bus.clear_control_signals(control_slab_id, clear_preempt=False, clear_steer=True)
                    if steer_callback is not None:
                        steer_updates = steer_callback(executed, {rk: rv.copy() for rk, rv in regs.items()})
                        if isinstance(steer_updates, dict):
                            for sk, sv in steer_updates.items():
                                s_key = self._reg_key(sk)
                                target_d = regs[s_key].shape[0] if s_key in regs else default_d
                                target_k = regs[s_key].shape[1] if s_key in regs else default_k
                                s_mat, s_def = duck_coerce_to_stiefel(
                                    sv, dim_d=target_d, rank_k=target_k, seed_salt=f"{self.session_salt}:steer:{executed}:{s_key}"
                                )
                                if not math.isfinite(s_def) or s_def > 1e-12:
                                    raise DuckVmRuntimeError(
                                        f"Mid-flight steer Stiefel defect exceeded 1e-12: {s_def:.3e}",
                                        code="STEER_STIEFEL_DEFECT",
                                        line=node.line,
                                        opcode="STEER_DELTA",
                                    )
                                _check_budget_and_store(s_key, s_mat, mark_written=True)
                                max_defect = max(max_defect, s_def)
                                if len(trace) < MAX_TRACE_ENTRIES:
                                    trace.append({"step": executed, "op": "STEER_DELTA", "dest": s_key, "d": target_d, "k": target_k, "defect": s_def})
            if first_halt_line is not None and node.line > first_halt_line:
                halt_reached = True
                break
            op = str(node.value).upper()
            attrs = node.attrs
            d = int(attrs.get("D", default_d))
            k = int(attrs.get("K", default_k))
            _validate_bounds_dk(d, k, ctx=f"Opcode {op}")

            init_flag = int(attrs.get("INIT", 1))
            retract_flag = int(attrs.get("RETRACT", 1))
            dest = self._reg_key(attrs.get("DEST", "0x0"))
            src_a = self._reg_key(attrs.get("A", dest))
            src_b = self._reg_key(attrs.get("B", "0x1"))

            if op in ("RETRACT_STIEFEL", "RETRACT_STIEFEL_MAT"):
                mat = self._get_or_init_reg(regs, dest, d, k, init_flag=1 if dest not in regs else init_flag)
                res, defect = safe_polar_project_fp64(mat)
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op == "SYMPLECTIC_COVARIANT_UK":
                if d % 2 != 0:
                    raise DuckVmRuntimeError(
                        f"SYMPLECTIC_COVARIANT_UK requires even D (got D={d})",
                        code="PARITY_VIOLATION",
                        line=node.line,
                        opcode=op,
                        expected_type="even integer D (D % 2 == 0)",
                        repair_hint="Set D to an even integer such as 16, 64, or 2048.",
                    )
                mat = self._get_or_init_reg(regs, src_a, d, k, init_flag=init_flag)
                theta = _validate_opcode_float(attrs.get("THETA", 0.05), "THETA")
                half = d // 2
                q_blk = mat[:half, :]
                p_blk = mat[half:, :]
                c, s = math.cos(theta), math.sin(theta)
                symp = np.empty_like(mat)
                symp[:half, :] = c * q_blk + s * p_blk
                symp[half:, :] = -s * q_blk + c * p_blk
                res, defect = safe_polar_project_fp64(symp)
                if not math.isfinite(defect) or defect > 1e-12:
                    raise DuckVmRuntimeError(
                        f"SYMPLECTIC_COVARIANT_UK Stiefel defect exceeded 1e-12: {defect:.3e}",
                        code="STIEFEL_DEFECT_EXCEEDED",
                        line=node.line,
                        opcode=op,
                    )
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op in ("COLLAPSE_MMIO", "COLLAPSE_1D_MMIO"):
                mat = self._get_or_init_reg(regs, src_a, d, k, init_flag=init_flag)
                res, defect = safe_polar_project_fp64(mat)
                _ = _exact_sum(res.ravel() * res.ravel())
                if not math.isfinite(defect) or defect > 1e-12:
                    raise DuckVmRuntimeError(
                        f"{op} Stiefel defect exceeded 1e-12: {defect:.3e}",
                        code="STIEFEL_DEFECT_EXCEEDED",
                        line=node.line,
                        opcode=op,
                    )
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op in ("ROT_SYMPLECTIC_UK", "ROT_LIE_SO", "EXP_SE3", "SYMPLECTIC_STEP"):
                mat = self._get_or_init_reg(regs, src_a, d, k, init_flag=init_flag)
                theta = _validate_opcode_float(attrs.get("THETA", 0.25), "THETA")
                rot = mat.copy()
                c, s = math.cos(theta), math.sin(theta)
                for r0 in range(0, d - 1, 2):
                    top = rot[r0, :].copy()
                    bot = rot[r0 + 1, :].copy()
                    rot[r0, :] = c * top - s * bot
                    rot[r0 + 1, :] = s * top + c * bot
                res, defect = safe_polar_project_fp64(rot)
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op in ("DIALECTIC_LYAPUNOV", "LOGIC_JOIN_SPAN"):
                a = self._get_or_init_reg(regs, src_a, d, k, init_flag=init_flag)
                b = self._get_or_init_reg(regs, src_b, d, k, init_flag=init_flag)
                alpha = _validate_opcode_float(attrs.get("ALPHA", 0.5), "ALPHA")
                gamma = _validate_opcode_float(attrs.get("GAMMA", 0.5), "GAMMA")
                comb = alpha * a + gamma * b
                if np.max(np.abs(comb)) < 1e-12:
                    raise DuckVmRuntimeError(
                        f"{op} produced an empty/zero combination",
                        code="EMPTY_RESULT",
                        line=node.line,
                        opcode=op,
                    )
                res, defect = safe_polar_project_fp64(comb)
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op == "LOGIC_ORTHO_NOT":
                a = self._get_or_init_reg(regs, src_a, d, k, init_flag=init_flag)
                b = self._get_or_init_reg(regs, src_b, d, k, init_flag=init_flag)
                comp = b - a @ (a.T @ b)
                if np.linalg.norm(comp, ord="fro") < 1e-10:
                    raise DuckVmRuntimeError(
                        "LOGIC_ORTHO_NOT produced an empty orthogonal complement",
                        code="EMPTY_RESULT",
                        line=node.line,
                        opcode=op,
                    )
                res, defect = safe_polar_project_fp64(comp)
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op in ("LOGIC_MEET_PROJ", "TANGENT_PROJECTION", "PROJECT_GRASSMANN"):
                a = self._get_or_init_reg(regs, src_a, d, k, init_flag=init_flag)
                b = self._get_or_init_reg(regs, src_b, d, k, init_flag=init_flag)
                proj = a @ (a.T @ b)
                if np.linalg.norm(proj, ord="fro") < 1e-10:
                    raise DuckVmRuntimeError(
                        f"{op} produced an empty intersection/projection",
                        code="EMPTY_RESULT",
                        line=node.line,
                        opcode=op,
                    )
                res, defect = safe_polar_project_fp64(proj)
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op == "LOGIC_SASAKI_IMPL":
                a = self._get_or_init_reg(regs, src_a, d, k, init_flag=init_flag)
                b = self._get_or_init_reg(regs, src_b, d, k, init_flag=init_flag)
                meet = a @ (a.T @ b)
                perp = b - meet
                hook = perp + 0.5 * meet
                res, defect = safe_polar_project_fp64(hook if retract_flag else (hook + 1e-6 * a))
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op == "LOGIC_FALSUM_GATE":
                a = self._get_or_init_reg(regs, src_a, d, k, init_flag=0)
                b = self._get_or_init_reg(regs, src_b, d, k, init_flag=0)
                tau = _validate_opcode_float(attrs.get("TAU", 1e-6), "TAU")
                if tau < 0.0:
                    raise DuckVmRuntimeError(f"Negative TAU rejected: {tau}")
                mode = str(attrs.get("MODE", "ORTHO")).upper()
                overlap = float(np.linalg.norm(a.T @ b, ord="fro"))
                # MODE=ORTHO checks exact subspace coincidence ||A^T B||_F == sqrt(k) (within 1e-6);
                # MODE=ANY_OVERLAP triggers whenever Frobenius inner overlap exceeds TAU.
                if mode == "ORTHO" and overlap > max(tau, 1e-2) and abs(overlap - math.sqrt(k)) < 1e-6:
                    falsum_triggered = True
                elif mode == "ANY_OVERLAP" and overlap > tau:
                    falsum_triggered = True
                defect = 0.0

            elif op == "ASSERT_STIEFEL":
                mat = self._get_or_init_reg(regs, dest, d, k, init_flag=0)
                diff = (mat.T @ mat) - np.eye(k, dtype=np.float64)
                # Strict unnormalized Frobenius norm ||X^T X - I_k||_F <= 1e-12 (no /k relaxation).
                defect = math.sqrt(max(0.0, _exact_sum(diff * diff)))
                if not math.isfinite(defect) or defect > 1e-12:
                    raise DuckVmRuntimeError(f"ASSERT_STIEFEL failed on {dest}: defect={defect:.3e}")
                max_defect = max(max_defect, defect)

            elif op == "NEUMAIER_REDUCE":
                a = self._get_or_init_reg(regs, src_a, d, k, init_flag=0)
                res, defect = safe_polar_project_fp64(a)
                _check_budget_and_store(dest, res, mark_written=True)
                max_defect = max(max_defect, defect)

            elif op == "REQUIRES":
                if not has_non_contract_exec_op:
                    raise DuckVmRuntimeError(
                        "StaticAdmissibilityError: program has REQUIRES without executable opcodes",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="REQUIRES",
                    )
                c_key = self._reg_key(attrs.get("SLAB", attrs.get("DEST", "0x0")))
                finite_flag = int(attrs.get("FINITE", 1))
                max_bytes = int(attrs.get("MAX_BYTES", mthc.MAX_SLAB_PAYLOAD_BYTES))
                min_rank = int(attrs.get("MIN_RANK", 1))
                if finite_flag != 1:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (REQUIRES): FINITE={finite_flag} must be 1 (fail-closed)",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="REQUIRES",
                    )
                if max_bytes <= 0 or max_bytes > mthc.MAX_SLAB_PAYLOAD_BYTES:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (REQUIRES): MAX_BYTES={max_bytes} out of (0, {mthc.MAX_SLAB_PAYLOAD_BYTES}]",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="REQUIRES",
                    )
                if min_rank < 1:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (REQUIRES): MIN_RANK={min_rank} must be >= 1",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="REQUIRES",
                    )
                if c_key not in referenced_exec_slabs:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (REQUIRES): SLAB {c_key} not referenced by any executable opcode",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="REQUIRES",
                    )
                active_requires.setdefault(c_key, []).append(
                    {"finite": finite_flag, "max_bytes": max_bytes, "min_rank": min_rank, "line": node.line}
                )
                if c_key in regs:
                    _verify_requires_pure(c_key, regs[c_key], node.line)
                dest = c_key
                defect = 0.0

            elif op == "ENSURES":
                if not has_non_contract_exec_op:
                    raise DuckVmRuntimeError(
                        "StaticAdmissibilityError: program has ENSURES without executable opcodes",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="ENSURES",
                    )
                c_key = self._reg_key(attrs.get("SLAB", attrs.get("DEST", "0x0")))
                tol_raw = float(attrs.get("STIEFEL_TOL", 1e-12))
                disjoint_flag = int(attrs.get("DISJOINT", 1))
                max_slabs_c = int(attrs.get("MAX_SLABS", mthc.MAX_BSS_SLABS))
                max_allowed_slabs = mthc.MAX_BSS_TOTAL_BYTES // mthc.SLAB_STRIDE_BYTES
                if not math.isfinite(tol_raw) or tol_raw <= 0.0 or tol_raw > 1e-6:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (ENSURES): invalid STIEFEL_TOL={tol_raw} (requires 0 < tol <= 1e-6)",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="ENSURES",
                    )
                if disjoint_flag not in (0, 1):
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (ENSURES): DISJOINT={disjoint_flag} must be 0 or 1",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="ENSURES",
                    )
                if max_slabs_c < 1 or max_slabs_c > max_allowed_slabs:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (ENSURES): MAX_SLABS={max_slabs_c} out of bounds (1..{max_allowed_slabs})",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="ENSURES",
                    )
                if c_key not in referenced_exec_slabs:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (ENSURES): SLAB {c_key} not referenced by any executable opcode",
                        code="CONTRACT_VIOLATION",
                        line=node.line,
                        opcode="ENSURES",
                    )
                pending_ensures.append(
                    {
                        "slab_key": c_key,
                        "stiefel_tol": tol_raw,
                        "disjoint": disjoint_flag,
                        "max_slabs": max_slabs_c,
                        "line": node.line,
                    }
                )
                dest = c_key
                defect = 0.0

            elif op == "HALT_EQUILIBRIUM":
                halt_reached = True
                defect = 0.0

            else:
                raise DuckVmRuntimeError(
                    f"Unsupported Mathesis opcode in DuckVM: {op}",
                    code="UNSUPPORTED_OPCODE",
                    line=node.line,
                    opcode=op,
                    expected_type="STIEFEL_ADMISSIBLE_OPCODE",
                    repair_hint="Use an opcode listed in MATHESIS_ISA_CONFORMITY.md.",
                )

            if active_requires and op not in ("REQUIRES", "ENSURES", "HALT_EQUILIBRIUM"):
                for touched_key in {dest, src_a, src_b}:
                    if touched_key in regs and touched_key in active_requires:
                        _verify_requires_pure(touched_key, regs[touched_key], node.line)

            executed += 1
            if len(trace) < MAX_TRACE_ENTRIES:
                trace.append({"step": executed, "op": op, "dest": dest, "d": d, "k": k, "defect": defect})
            if halt_reached:
                break

        if (not halt_reached) and (first_halt_line is not None) and (first_halt_line >= ops[-1].line):
            halt_reached = True
            executed += 1
            if len(trace) < MAX_TRACE_ENTRIES:
                trace.append({"step": executed, "op": "HALT_EQUILIBRIUM", "dest": "-", "d": default_d, "k": default_k, "defect": 0.0})

        if pending_ensures:
            for ens in pending_ensures:
                ekey = ens["slab_key"]
                if ekey not in regs:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (ENSURES): SLAB {ekey} was never materialized before halt",
                        code="CONTRACT_VIOLATION",
                        line=ens["line"],
                        opcode="ENSURES",
                    )
                if len(regs) > ens["max_slabs"]:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (ENSURES): num_slabs={len(regs)} exceeds MAX_SLABS={ens['max_slabs']}",
                        code="CONTRACT_VIOLATION",
                        line=ens["line"],
                        opcode="ENSURES",
                    )
                emat = regs[ekey]
                ek = emat.shape[1]
                ediff = (emat.T @ emat) - np.eye(ek, dtype=np.float64)
                edefect = math.sqrt(max(0.0, _exact_sum(ediff * ediff)))
                if not math.isfinite(edefect) or edefect > ens["stiefel_tol"]:
                    raise DuckVmRuntimeError(
                        f"ContractViolationError (ENSURES): SLAB {ekey} defect={edefect:.3e} > STIEFEL_TOL={ens['stiefel_tol']:.3e}",
                        code="CONTRACT_VIOLATION",
                        line=ens["line"],
                        opcode="ENSURES",
                    )
                max_defect = max(max_defect, edefect)
                if ens["disjoint"] == 1:
                    for okey, omat in regs.items():
                        if okey != ekey and (omat is emat or np.shares_memory(emat, omat)):
                            raise DuckVmRuntimeError(
                                f"ContractViolationError (ENSURES): SLAB {ekey} aliases memory with {okey} (DISJOINT=1)",
                                code="CONTRACT_VIOLATION",
                                line=ens["line"],
                                opcode="ENSURES",
                            )

        if required_output_reg is not None:
            req_key = self._reg_key(required_output_reg)
            if req_key not in written_regs:
                raise DuckVmRuntimeError(
                    f"Required output register {req_key} was never written by any program opcode",
                    code="OUTPUT_REG_NOT_WRITTEN",
                )
            if not halt_reached:
                raise DuckVmRuntimeError("Program terminated without executing HALT_EQUILIBRIUM")

        ordered_keys = sorted(regs.keys())
        checksum_arr = (
            np.concatenate([regs[k_name].ravel() for k_name in ordered_keys])
            if ordered_keys
            else np.zeros(1, dtype=np.float64)
        )
        neumaier_chk = _exact_sum(checksum_arr * checksum_arr)
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        out_regs = {k_name: mat.copy() for k_name in ordered_keys for mat in (regs[k_name],)}
        receipt = DuckVmReceipt(
            status="PASS" if halt_reached else "PASS_NO_HALT",
            mode="DUCK_REALTIME_NO_COMPILE",
            opcodes_executed=executed,
            halt_reached=halt_reached,
            max_stiefel_defect=max_defect,
            neumaier_checksum=neumaier_chk,
            register_shapes={k_name: out_regs[k_name].shape for k_name in ordered_keys},
            falsum_triggered=falsum_triggered,
            latency_ms=dt_ms,
            label_sideband_count=sideband_count,
            trace=trace,
        )
        return out_regs, receipt
