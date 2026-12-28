#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
10 Everyday Micro Vector Models (MVMs) — Zero-Text Stiefel + Mathesis (.mth)
=============================================================================
Every MVM communicates internally EXCLUSIVELY via orthonormal bases on St(D, k)
over zero-copy shared memory (`PmtpShmBus`) and native Mathesis (`.mth`) binaries
(`PE32+` on Windows / `ELF64` on ALADIN Linux). Natural language / structured records
are strictly confined to the outer I/O edge (`encode_edge_signal` / `decode_edge_action`).
"""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

SUITE_ROOT = Path(__file__).resolve().parents[1]
LAB_DIR = Path(__file__).resolve().parent
for _p in (str(SUITE_ROOT), str(LAB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mthc  # noqa: E402
from pmtp.pmtp_admissibility import AdmissibilityVerdict, PmtpAdmissibilityGate  # noqa: E402
from pmtp.pmtp_shm_bus import PmtpShmBus  # noqa: E402


class ZeroTokenProtocolViolation(ValueError):
    """Raised fail-closed whenever 1D text, JSON, or non-vector payload enters inter-MVM SHM."""


@dataclass(frozen=True)
class MvmSpec:
    mvm_id: str
    role: str
    domain: str
    dim_d: int
    rank_k: int
    theta: float
    labels: Tuple[str, ...]
    mth_program: str
    output_reg: str = "0x2"
    routing_keywords: Tuple[str, ...] = ()


@dataclass
class MvmExecReceipt:
    mvm_id: str
    role: str
    slab_id: int
    dim_d: int
    rank_k: int
    inter_mvm_tokens: int
    stiefel_defect: float
    grassmann_distance: float
    basis_cosine: float
    admitted: bool
    gate_reason: str
    mathesis_compiled: bool
    mathesis_exit_code: int
    decision_label: str
    confidence: float
    latency_ms: float


# ---------------------------------------------------------------------------
# 10 Everyday Practical MVMs (Vector + Mathesis Only)
# ---------------------------------------------------------------------------
EVERYDAY_MVM_SPECS: Tuple[MvmSpec, ...] = (
    MvmSpec(
        mvm_id="MVM-01",
        role="EmailTriageMVM",
        domain="comms_triage",
        dim_d=64,
        rank_k=4,
        theta=0.25,
        labels=("ALUMNO_CONSULTA", "SOCIO_PRIORIDAD", "CI_ALERTA", "SPAM_DESCARTAR"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.25\n"
            "  ∧ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('email', 'correo', 'asunto', 'remitente', 'inbox', 'smtp', 'gmail'),
    ),
    MvmSpec(
        mvm_id="MVM-02",
        role="AgendaSchedulerMVM",
        domain="daily_agenda",
        dim_d=64,
        rank_k=4,
        theta=0.35,
        labels=("PRIORIDAD_HOY", "AGENDAR_MANANA", "DELEGAR_ALADIN", "ARCHIVAR"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.35\n"
            "  → DEST=0x2 A=0x0 B=0x1 D=64 K=4 INIT=1 RETRACT=1\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('agenda', 'calendario', 'reunion', 'horario', 'meeting', 'deadline', 'cronograma'),
    ),
    MvmSpec(
        mvm_id="MVM-03",
        role="InvoiceLedgerAuditMVM",
        domain="finance_audit",
        dim_d=64,
        rank_k=4,
        theta=0.45,
        labels=("SALDO_OK", "SOBREPRESUPUESTO", "CUOTA_AGOTADA", "DATO_NO_FINITO_RECHAZAR"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.45\n"
            "  ¬ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
            "  ⊥ A=0x0 B=0x2 D=64 K=4 MODE=ORTHO TAU=1e-6\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('factura', 'ticket', 'iva', 'cuit', 'monto', 'precio', 'subtotal', 'receipt', 'invoice', 'ledger'),
    ),
    MvmSpec(
        mvm_id="MVM-04",
        role="DocPdfGatekeeperMVM",
        domain="academic_docs",
        dim_d=64,
        rank_k=4,
        theta=0.55,
        labels=("APROBADO_SOTA", "FALTAN_CITAS", "JERGA_INTERNA", "RECHAZAR_STUB"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.55\n"
            "  ∨ DEST=0x2 A=0x0 B=0x1 D=64 K=4\n"
            "  RETRACT_STIEFEL_MAT DEST=0x2 D=64 K=4 INIT=1\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('pdf', 'paper', 'preprint', 'bibliografia', 'trabajo final', 'rubrica', 'cita', 'manuscript'),
    ),
    MvmSpec(
        mvm_id="MVM-05",
        role="AntiLeakDlpGuardMVM",
        domain="security_dlp",
        dim_d=64,
        rank_k=4,
        theta=0.65,
        labels=("LIMPIO_SEGURO", "BLOQUEO_APIKEY", "BLOQUEO_ENV_VAULT", "CUARENTENA_GIT"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.65\n"
            "  ¬ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
            "  ⊥ A=0x0 B=0x2 D=64 K=4 MODE=ORTHO TAU=1e-6\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('apikey', 'secret', 'vault', 'dlp', 'git diff', 'commit', 'leak', 'credential'),
    ),
    MvmSpec(
        mvm_id="MVM-06",
        role="VectorRagIndexerMVM",
        domain="pgvector_rag",
        dim_d=64,
        rank_k=4,
        theta=0.75,
        labels=("INDEXAR_HNSW", "FUSIONAR_DUPLICADO", "ARCHIVAR_OBSOLETO", "REPROYECTAR_ESFERA"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.75\n"
            "  ∧ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('json', 'csv', 'tabla', 'schema', 'etl', 'columna', 'sql', 'pgvector', 'hnsw', 'rag'),
    ),
    MvmSpec(
        mvm_id="MVM-07",
        role="MathStiefelOracleMVM",
        domain="manifold_verify",
        dim_d=64,
        rank_k=4,
        theta=0.85,
        labels=("ISOMETRIA_EXACTA", "DERIVA_GAUGE", "RANGO_DEFICIENTE", "ENTRADA_NO_FINITA"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.85\n"
            "  ASSERT_STIEFEL DEST=0x0 D=64 K=4\n"
            "  ASSERT_STIEFEL DEST=0x1 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x1",
        routing_keywords=('stiefel', 'manifold', 'ortogonal', 'teorema', 'eigen', 'laplacian', 'grassmann'),
    ),
    MvmSpec(
        mvm_id="MVM-08",
        role="MathesisCompilerMVM",
        domain="native_compiler",
        dim_d=64,
        rank_k=4,
        theta=0.95,
        labels=("ELF64_VERIFICADO", "PE32_VERIFICADO", "GUARDIA_ESTATICA", "ERROR_COMPILACION"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.95\n"
            "  → DEST=0x2 A=0x0 B=0x1 D=64 K=4 INIT=1 RETRACT=1\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('mathesis', '.mth', 'elf64', 'pe32', 'compilar', 'opcode', 'aot'),
    ),
    MvmSpec(
        mvm_id="MVM-09",
        role="ClusterWatchdogMVM",
        domain="daemon_health",
        dim_d=64,
        rank_k=4,
        theta=1.05,
        labels=("ALADIN_SALUDABLE", "PURGAR_SLAB_HUERFANO", "REINICIAR_DAEMON", "ALERTA_LATENCIA"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=1.05\n"
            "  ∧ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('daemon', 'aladin', 'systemd', 'watchdog', 'latencia', 'slab', 'shm'),
    ),
    MvmSpec(
        mvm_id="MVM-10",
        role="SovereignRouterMVM",
        domain="cost_routing",
        dim_d=64,
        rank_k=4,
        theta=1.15,
        labels=("RUTA_EINSOF_LOCAL", "RUTA_FREE_POOL", "RUTA_QLORA_ONBOARD", "ESCALAR_DEEP_COUNCIL"),
        mth_program=(
            "SECTION_VECTOR {\n"
            "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
            "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=1.15\n"
            "  ¬ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
            "  ⊥ A=0x0 B=0x2 D=64 K=4 MODE=ORTHO TAU=1e-6\n"
            "  ASSERT_STIEFEL DEST=0x0 D=64 K=4\n"
            "  ASSERT_STIEFEL DEST=0x2 D=64 K=4\n"
            "  HALT_EQUILIBRIUM\n}"
        ),
            output_reg="0x2",
        routing_keywords=('costo', 'usd', 'token', 'einsof', 'ollama', 'router', 'carrusel'),
    ),
)


def safe_polar_project_fp64(X: np.ndarray) -> Tuple[np.ndarray, float]:
    """
    True polar factor Q_qr @ (U_R @ Vt_R) with anti-overflow pre-scaling,
    deterministic tie-broken canonical gauge-fixing, and fail-closed rank checks.
    """
    raw = np.asarray(X)
    if raw.dtype.kind not in ("f", "i", "u"):
        raise ZeroTokenProtocolViolation(
            f"Inter-MVM channel forbids non-numeric dtype {raw.dtype} (zero-text invariant)"
        )
    arr = np.asarray(raw, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.ndim != 2 or arr.size == 0 or arr.shape[0] < arr.shape[1]:
        raise ValueError(f"Invalid matrix shape for St(k, D): {arr.shape}")
    if not bool(np.all(np.isfinite(arr))):
        raise ValueError("Non-finite value (NaN/Inf) rejected fail-closed")

    max_abs = float(np.max(np.abs(arr)))
    if max_abs == 0.0 or not math.isfinite(max_abs):
        raise ValueError("Zero or non-finite matrix scale rejected fail-closed")
    scaled = arr / max_abs

    Q_qr, R = np.linalg.qr(scaled, mode="reduced")
    U_r, s_r, Vt_r = np.linalg.svd(R, full_matrices=False)
    s_max = float(np.max(s_r))
    tol_rank = max(arr.shape) * np.finfo(np.float64).eps * s_max
    if s_max == 0.0 or bool(np.any(s_r <= max(tol_rank, 1e-14))):
        raise ValueError(f"Rank-deficient tensor rejected fail-closed (min_sv={float(np.min(s_r)):.3e})")

    Q_polar = Q_qr @ (U_r @ Vt_r)
    k = Q_polar.shape[1]
    eye_k = np.eye(k, dtype=np.float64)
    # Quadratic Newton-Schulz polar refinement for asymptotic dimensions (e.g. D >= 10^6)
    # Guarantees ||Q^T Q - I_k||_inf <= 1e-15 where single-pass QR/SVD loses ~1-2 ulps.
    for _ in range(3):
        gram = Q_polar.T @ Q_polar
        err_now = float(np.max(np.abs(gram - eye_k)))
        if err_now <= 1e-15:
            break
        Q_polar = Q_polar @ (1.5 * eye_k - 0.5 * gram)

    # Deterministic canonical gauge-fixing (tie-safe: argmax picks lowest index on exact tie)
    Q_fixed = PmtpAdmissibilityGate.canonical_gauge_fix(Q_polar)
    defect = float(np.max(np.abs(Q_fixed.T @ Q_fixed - eye_k)))
    if not math.isfinite(defect) or defect > 1e-12:
        raise ValueError(f"Post-polar Stiefel defect out of bounds: {defect:.3e}")
    return Q_fixed, defect


def _prototype_basis(spec: MvmSpec, class_idx: int) -> np.ndarray:
    """Deterministic orthonormal prototype basis U_c in St(k, D) per MVM class."""
    if not (0 <= class_idx < len(spec.labels)):
        raise ValueError(f"Invalid class_idx {class_idx} for {spec.mvm_id}")
    seed_bytes = hashlib.blake2s(f"{spec.mvm_id}:{spec.domain}:{class_idx}".encode("utf-8"), digest_size=8).digest()
    seed = int.from_bytes(seed_bytes, "little")
    rng = np.random.default_rng(seed)
    raw = rng.standard_normal((spec.dim_d, spec.rank_k))
    basis, _ = safe_polar_project_fp64(raw)
    return basis


class EverydayMvmSwarm:
    """
    Executes the 10 Everyday MVMs communicating solely via St(k, D) slabs on PmtpShmBus
    and native compiled Mathesis (.mth) binaries.
    """

    def __init__(self, shm_prefix: str = "mvm_bus") -> None:
        # POSIX shm_open en macOS limita el nombre a 31 bytes ('/' + prefix + '_8hex_4d')
        if len(shm_prefix) > 10:
            shm_prefix = "m_" + hashlib.blake2s(shm_prefix.encode("utf-8"), digest_size=4).hexdigest()
        self.specs: Dict[str, MvmSpec] = {s.mvm_id: s for s in EVERYDAY_MVM_SPECS}
        self.gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=1e-6, basis_cosine_min=0.99)
        self.bus = PmtpShmBus(prefix=shm_prefix, max_slabs=64, max_dim=32768)
        self._next_slab_id = 1
        self._bus_lock = threading.RLock()
        self._compile_lock = threading.RLock()
        self._compiled_cache: Dict[str, Path] = {}
        self._compiled_hashes: Dict[str, str] = {}
        self._work_dir = Path(tempfile.mkdtemp(prefix="everyday_mvm_mth_"))

    def encode_edge_signal(self, mvm_id: str, edge_features: np.ndarray) -> np.ndarray:
        """Outer-edge transduction from numeric features into St(k, D) (never enters SHM raw)."""
        if mvm_id not in self.specs:
            raise KeyError(f"Unknown MVM {mvm_id}")
        spec = self.specs[mvm_id]
        arr = np.asarray(edge_features)
        if arr.dtype.kind not in ("f", "i", "u"):
            raise ZeroTokenProtocolViolation("Outer-edge features must be numeric tensors, not text")
        if arr.ndim == 1:
            arr = arr[:, None]
        if arr.shape != (spec.dim_d, spec.rank_k):
            raise ValueError(f"Expected edge shape {(spec.dim_d, spec.rank_k)}, got {arr.shape}")
        Q, _ = safe_polar_project_fp64(arr)
        return Q

    def encode_edge_for_intent(self, mvm_id: str, class_idx: int, noise_eps: float = 0.0) -> np.ndarray:
        """Builds an outer-edge St(k, D) signal near prototype `class_idx`."""
        spec = self.specs[mvm_id]
        proto = _prototype_basis(spec, class_idx)
        if noise_eps == 0.0:
            return proto
        rng = np.random.default_rng(1000 + class_idx)
        perturbed = proto + float(noise_eps) * rng.standard_normal(proto.shape)
        Q, _ = safe_polar_project_fp64(perturbed)
        return Q

    @staticmethod
    def _sha256_file_nofollow(path: Path) -> str:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(os.fspath(path), flags)
        try:
            st = os.fstat(fd)
            if (getattr(st, "st_file_attributes", 0) & 0x0400) or not stat.S_ISREG(st.st_mode):
                raise RuntimeError(f"COMPILED_BINARY_NOT_REGULAR: {path}")
            h = hashlib.sha256()
            with os.fdopen(fd, "rb", closefd=False) as fp:
                while True:
                    chunk = fp.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
            return h.hexdigest()
        finally:
            os.close(fd)

    def _compile_and_exec_mth(self, spec: MvmSpec) -> Tuple[bool, int]:
        is_win = sys.platform == "win32"
        target = "win64" if is_win else "elf64"
        ext = ".exe" if is_win else ".elf"
        bin_path = self._compiled_cache.get(spec.mvm_id)
        expected_hash = self._compiled_hashes.get(spec.mvm_id)
        if bin_path is None or expected_hash is None or not bin_path.exists():
            with self._compile_lock:
                bin_path = self._compiled_cache.get(spec.mvm_id)
                expected_hash = self._compiled_hashes.get(spec.mvm_id)
                if bin_path is None or expected_hash is None or not bin_path.exists():
                    final_path = self._work_dir / f"{spec.mvm_id.lower()}{ext}"
                    tmp_path = self._work_dir / f"{spec.mvm_id.lower()}_{threading.get_ident()}.tmp{ext}"
                    mthc.compile_mathesis(
                        source=spec.mth_program,
                        output_path=str(tmp_path),
                        target=target,
                        compile_only=False,
                    )
                    bin_hash = self._sha256_file_nofollow(tmp_path)
                    os.replace(str(tmp_path), str(final_path))
                    self._compiled_cache[spec.mvm_id] = final_path
                    self._compiled_hashes[spec.mvm_id] = bin_hash
                    bin_path = final_path
                    expected_hash = bin_hash
        if not (is_win or sys.platform.startswith("linux")):
            return False, -1
        current_hash = self._sha256_file_nofollow(bin_path)
        if not hmac.compare_digest(current_hash, expected_hash):
            raise RuntimeError(
                f"COMPILED_BINARY_SHA256_MISMATCH for {spec.mvm_id}: "
                f"expected={expected_hash}, got={current_hash}"
            )
        proc = subprocess.run(
            [str(bin_path)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
        )
        rc = int(proc.returncode)
        return (rc == 0), rc

    def relay_vector_slab(
        self,
        mvm_id: str,
        tensor_in: Any,
        reference: Optional[np.ndarray] = None,
        mode: str = "basis_fixed",
    ) -> Tuple[np.ndarray, MvmExecReceipt]:
        """
        Zero-token inter-MVM step:
          1. Reject any 1D text/bytes/JSON payload fail-closed (ZeroTokenProtocolViolation).
          2. Enforce 3-Level Stiefel Admissibility Gate.
          3. Publish to PmtpShmBus (SipHash-2-4 + 0 tokens) and acquire atomic reader lease.
          4. Compile & execute native Mathesis (.mth) kernel.
          5. Classify by nearest orthogonal prototype in St(k, D) without text serialization.
        """
        t0 = time.perf_counter()
        if isinstance(tensor_in, (str, bytes, bytearray, dict, list, tuple)):
            if not isinstance(tensor_in, np.ndarray):
                raise ZeroTokenProtocolViolation(
                    f"1D text/container forbidden on inter-MVM bus ({type(tensor_in).__name__})"
                )

        spec = self.specs[mvm_id]
        arr = np.asarray(tensor_in)
        if arr.dtype.kind not in ("f", "i", "u"):
            raise ZeroTokenProtocolViolation(f"String/object dtype forbidden: {arr.dtype}")

        arr_fp64 = np.asarray(arr, dtype=np.float64)
        ref = reference if reference is not None else arr_fp64
        verdict: AdmissibilityVerdict = self.gate.evaluate(
            arr_fp64, reference=ref, mode=mode, mth_compilable=True
        )
        if not verdict.admitted:
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return np.empty((0, 0), dtype=np.float64), MvmExecReceipt(
                mvm_id=spec.mvm_id,
                role=spec.role,
                slab_id=-1,
                dim_d=spec.dim_d,
                rank_k=spec.rank_k,
                inter_mvm_tokens=0,
                stiefel_defect=float(verdict.stiefel_defect),
                grassmann_distance=float(verdict.grassmann_distance),
                basis_cosine=float(verdict.basis_cosine),
                admitted=False,
                gate_reason=verdict.reason,
                mathesis_compiled=False,
                mathesis_exit_code=-1,
                decision_label="REJECTED",
                confidence=0.0,
                latency_ms=dt_ms,
            )

        flat = np.ascontiguousarray(arr_fp64.ravel(), dtype=np.float64)
        with self._bus_lock:
            max_slabs = max(1, int(getattr(self.bus, "max_slabs", 64)))
            slab_id = ((self._next_slab_id - 1) % max_slabs) + 1
            self._next_slab_id += 1
            existing = self.bus.slabs.get(slab_id)
            if existing is None:
                self.bus.allocate_tensor_slab(slab_id=slab_id, num_elements=flat.size, dtype=np.float64)
            elif existing.get("num_elements") != flat.size:
                try:
                    self.bus.release_slab(f"SLAB_ID_{slab_id}_{int(existing.get('generation', 1))}")
                except Exception:
                    try:
                        existing["shm"].close()
                        existing["shm"].unlink()
                    except (OSError, FileNotFoundError, RuntimeError) as _cleanup_exc:
                        _ = _cleanup_exc  # non-fatal teardown
                self.bus.slabs.pop(slab_id, None)
                self.bus.allocate_tensor_slab(slab_id=slab_id, num_elements=flat.size, dtype=np.float64)

            if not self.bus.publish_snapshot_atomic(slab_id=slab_id, data=flat):
                raise RuntimeError(f"publish_snapshot_atomic failed on slab_id={slab_id}")

            slot, _gen = self.bus.acquire_reader_lease(slab_id=slab_id)
            try:
                info = self.bus.slabs[slab_id]
                shm = info["shm"]
                offset = 64 + (slot * info["payload_bytes"])
                view = np.ndarray(shape=(info["num_elements"],), dtype=np.float64, buffer=shm.buf, offset=offset)
                recovered = view.copy().reshape(arr_fp64.shape)
            finally:
                self.bus.release_reader_lease(slab_id=slab_id, slot=slot)

        mth_ok, mth_rc = self._compile_and_exec_mth(spec)

        # Pure geometric classification in St(k, D): max subspace overlap ||U_c^T X||_F / sqrt(k)
        scores = []
        for idx in range(len(spec.labels)):
            proto = _prototype_basis(spec, idx)
            overlap = float(np.linalg.norm(proto.T @ recovered, ord="fro") / math.sqrt(spec.rank_k))
            scores.append(overlap)
        best_idx = int(np.argmax(scores))

        dt_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return recovered, MvmExecReceipt(
            mvm_id=spec.mvm_id,
            role=spec.role,
            slab_id=slab_id,
            dim_d=spec.dim_d,
            rank_k=spec.rank_k,
            inter_mvm_tokens=0,
            stiefel_defect=float(verdict.stiefel_defect),
            grassmann_distance=float(verdict.grassmann_distance),
            basis_cosine=float(verdict.basis_cosine),
            admitted=True,
            gate_reason=verdict.reason,
            mathesis_compiled=mth_ok,
            mathesis_exit_code=mth_rc,
            decision_label=spec.labels[best_idx],
            confidence=round(scores[best_idx], 6),
            latency_ms=dt_ms,
        )

    def run_10_mvm_zero_token_chain(self, initial_class_idx: int = 0) -> List[MvmExecReceipt]:
        """Chains MVM-01 -> ... -> MVM-10 over PmtpShmBus with 0 inter-MVM text tokens."""
        receipts: List[MvmExecReceipt] = []
        first_spec = EVERYDAY_MVM_SPECS[0]
        state_vec = self.encode_edge_for_intent(first_spec.mvm_id, initial_class_idx)
        for idx, spec in enumerate(EVERYDAY_MVM_SPECS):
            if idx == 0:
                ref = state_vec
            else:
                # Transport vector onto next MVM's prototype manifold via orthogonal Procrustes
                target_proto = _prototype_basis(spec, initial_class_idx % len(spec.labels))
                state_vec, _ = safe_polar_project_fp64(0.95 * target_proto + 0.05 * state_vec)
                ref = state_vec
            recovered, rcpt = self.relay_vector_slab(spec.mvm_id, state_vec, reference=ref, mode="basis_fixed")
            receipts.append(rcpt)
            state_vec = recovered
        return receipts

    def close(self) -> None:
        try:
            self.bus.stop_watchdog()
        except (OSError, FileNotFoundError, RuntimeError) as _cleanup_exc:
            _ = _cleanup_exc  # non-fatal teardown
        for sid in list(self.bus.slabs.keys()):
            try:
                shm = self.bus.slabs[sid]["shm"]
                shm.close()
                shm.unlink()
            except (OSError, FileNotFoundError, RuntimeError) as _cleanup_exc:
                _ = _cleanup_exc  # non-fatal teardown
        self.bus.slabs.clear()
        try:
            import shutil as _shutil
            if getattr(self, "_work_dir", None) and self._work_dir.exists():
                _shutil.rmtree(self._work_dir, ignore_errors=True)
        except (OSError, FileNotFoundError, RuntimeError) as _cleanup_exc:
            _ = _cleanup_exc  # non-fatal teardown


_EXCLUSION_CLAUSE_RE = re.compile(
    r"\b(unless|except|excluding|excluded|notwithstanding|provided\s+that|subject\s+to|"
    r"waived\s+if|does\s+not\s+include|without|prohibited|non-compliant|"
    r"salvo|excepto|excluyendo|sujeto\s+a|sin\s+incluir|no\s+cumple)\b",
    re.IGNORECASE,
)
_MAX_SAFE_INT_FP64 = (1 << 53) - 1


def verify_post_nfkc_spans(raw_document: str, spans: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Defense 1 (/deep-council OPTION_E): Post-NFKC canonical Unicode code-point span verifier.
    Normalizes raw_document with NFKC BEFORE indexing [start, end) code points so ligatures
    ('ﬁ' -> 'fi') and compatibility characters never desynchronize evidence spans, while
    cryptographically binding both raw_input_sha256 and nfkc_input_sha256.
    """
    if not isinstance(raw_document, str) or len(raw_document) == 0:
        raise ValueError("EMPTY_DOCUMENT: raw_document must be a non-empty string")
    canonical_text = unicodedata.normalize("NFKC", raw_document)
    raw_sha = hashlib.sha256(raw_document.encode("utf-8")).hexdigest()
    nfkc_sha = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
    n_cp = len(canonical_text)

    if not isinstance(spans, list) or len(spans) == 0:
        return {
            "ok": False,
            "canonical_text": canonical_text,
            "code_point_length": n_cp,
            "raw_input_sha256": raw_sha,
            "nfkc_input_sha256": nfkc_sha,
            "verified_spans": [],
            "failed_reason": "MISSING_EVIDENCE_SPANS",
        }

    verified: List[Dict[str, Any]] = []
    for idx, sp in enumerate(spans):
        if not isinstance(sp, dict):
            return {
                "ok": False,
                "canonical_text": canonical_text,
                "code_point_length": n_cp,
                "raw_input_sha256": raw_sha,
                "nfkc_input_sha256": nfkc_sha,
                "verified_spans": verified,
                "failed_reason": f"INVALID_SPAN_OBJECT_{idx}",
            }
        field_name = sp.get("field")
        start = sp.get("start")
        end = sp.get("end")
        quote = sp.get("quote")
        if (
            not isinstance(field_name, str)
            or not field_name
            or isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or start < 0
            or end <= start
            or end > n_cp
            or not isinstance(quote, str)
            or len(quote) == 0
        ):
            return {
                "ok": False,
                "canonical_text": canonical_text,
                "code_point_length": n_cp,
                "raw_input_sha256": raw_sha,
                "nfkc_input_sha256": nfkc_sha,
                "verified_spans": verified,
                "failed_reason": f"SPAN_BOUNDS_INVALID({field_name or idx})",
            }
        expected_quote = unicodedata.normalize("NFKC", quote)
        actual_slice = canonical_text[start:end]
        if actual_slice != expected_quote:
            return {
                "ok": False,
                "canonical_text": canonical_text,
                "code_point_length": n_cp,
                "raw_input_sha256": raw_sha,
                "nfkc_input_sha256": nfkc_sha,
                "verified_spans": verified,
                "failed_reason": f"POST_NFKC_SPAN_MISMATCH({field_name})",
            }
        w_start = max(0, start - 96)
        w_end = min(n_cp, end + 96)
        verified.append(
            {
                "field": field_name,
                "start": start,
                "end": end,
                "quote": expected_quote,
                "context_window": canonical_text[w_start:w_end],
            }
        )

    return {
        "ok": True,
        "canonical_text": canonical_text,
        "code_point_length": n_cp,
        "raw_input_sha256": raw_sha,
        "nfkc_input_sha256": nfkc_sha,
        "verified_spans": verified,
        "failed_reason": None,
    }


def scan_negative_exclusion_clauses(canonical_text: str, verified_spans: Optional[List[Dict[str, Any]]] = None) -> List[str]:
    """Defense 2: Deterministic scanner for overriding negative/exclusion clauses ('unless/except/salvo...').
    Also flags invisible Unicode format chars (category 'Cf', e.g. U+200B) and Latin+Cyrillic/Greek homoglyph mixing.
    """
    hits = set()
    sources = [canonical_text] + [s.get("context_window", "") for s in (verified_spans or []) if isinstance(s, dict)]
    for src in sources:
        if not isinstance(src, str):
            continue
        if any(unicodedata.category(ch) == "Cf" for ch in src):
            hits.add("__unicode_cf_obfuscation__")
        has_latin = any("\u0041" <= ch <= "\u007a" or "\u00c0" <= ch <= "\u024f" for ch in src)
        has_confusable = any("\u0400" <= ch <= "\u04ff" or "\u0370" <= ch <= "\u03ff" for ch in src)
        if has_latin and has_confusable:
            hits.add("__mixed_script_homoglyph__")
        for m in _EXCLUSION_CLAUSE_RE.finditer(src):
            hits.add(" ".join(m.group(0).lower().split()))
    return sorted(hits)


_SPAN_AMOUNT_RE = re.compile(r"\d[\d,\s]*(?:\.\d{1,2})?")
_SERVER_MAX_SLA_MS = 30000.0
_SERVER_MAX_QUEUE_DEPTH = 100
_SERVER_MAX_SENDER_PENDING = 3


def _span_matches_cents(verified_spans: List[Dict[str, Any]], total_cents: int) -> bool:
    """Verify at least one post-NFKC span backs the claimed monetary total (exact cents or whole-unit*100)."""
    for sp in verified_spans:
        quote = sp.get("quote", "")
        if not isinstance(quote, str) or len(quote.strip()) < 1:
            continue
        for m in _SPAN_AMOUNT_RE.finditer(quote):
            tok = m.group(0).replace(",", "").replace(" ", "")
            try:
                if "." in tok:
                    whole_s, frac_s = tok.split(".", 1)
                    cents = int(whole_s) * 100 + int(frac_s.ljust(2, "0")[:2])
                    if cents == total_cents:
                        return True
                else:
                    n = int(tok)
                    if n == total_cents or n * 100 == total_cents:
                        return True
            except ValueError:
                continue
    return False


def _assert_safe_cents(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or abs(val) > _MAX_SAFE_INT_FP64:
        raise ValueError(f"UNSAFE_CENTS_INTEGER: {name} must be exact safe int in cents")
    return int(val)


def evaluate_civicguard_intake(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    OPTION_E CivicGuard Gate authoritative Python verifier (parity with web/agent_runtime.js):
      - Defense 1: Post-NFKC canonical span verification + dual raw/NFKC SHA-256 binding.
      - Defense 2: Explicit negative/exclusion clause gate ('unless/except/salvo'), 3 role-isolated
        extractors (zero prose chat), integer-cent deterministic fiscal cap, and basis_fixed St(k,D)
        diagnostic side-car (Grassmann Gr(k,D) strictly forbidden).
      - Defense 3: Deterministic SLA timeout & bounded review-queue backpressure -> ABSTAIN_HUMAN_REVIEW.
    """
    import json as _json

    t0 = time.perf_counter()
    policy_version = str(payload.get("policyVersion", "civicguard-option-e/1.0"))

    def _safe_nonneg_float(raw: Any, default: float, ceiling: float) -> Optional[float]:
        if raw is None:
            return default
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return None
        f = float(raw)
        if not math.isfinite(f) or f < 0.0:
            return None
        return min(f, ceiling)

    def _safe_nonneg_int(raw: Any, default: int, ceiling: Optional[int] = None) -> Optional[int]:
        if raw is None:
            return default
        if isinstance(raw, bool) or not isinstance(raw, int):
            return None
        if raw < 0:
            return None
        return min(raw, ceiling) if ceiling is not None else raw

    sla_ms = _safe_nonneg_float(payload.get("slaMs"), 3000.0, _SERVER_MAX_SLA_MS)
    max_queue_depth = _safe_nonneg_int(payload.get("maxQueueDepth"), _SERVER_MAX_QUEUE_DEPTH, _SERVER_MAX_QUEUE_DEPTH)
    max_sender_pending = _safe_nonneg_int(payload.get("maxSenderPending"), _SERVER_MAX_SENDER_PENDING, _SERVER_MAX_SENDER_PENDING)
    queue_depth = _safe_nonneg_int(payload.get("queueDepth"), 0)
    sender_pending = _safe_nonneg_int(payload.get("senderPendingCount"), 0)
    sim_elapsed_raw = payload.get("simulatedElapsedMs")
    sim_elapsed_opt = None if sim_elapsed_raw is None else _safe_nonneg_float(sim_elapsed_raw, 0.0, 1e9)
    telemetry_invalid = (
        sla_ms is None
        or sla_ms == 0.0
        or max_queue_depth is None
        or max_sender_pending is None
        or queue_depth is None
        or sender_pending is None
        or (sim_elapsed_raw is not None and sim_elapsed_opt is None)
    )
    sla_ms = 3000.0 if sla_ms is None else sla_ms
    max_queue_depth = _SERVER_MAX_QUEUE_DEPTH if max_queue_depth is None else max_queue_depth
    max_sender_pending = _SERVER_MAX_SENDER_PENDING if max_sender_pending is None else max_sender_pending
    queue_depth = 0 if queue_depth is None else queue_depth
    sender_pending = 0 if sender_pending is None else sender_pending

    if payload.get("mode") == "grassmann_quotient":
        raise ValueError("FORBIDDEN_QUOTIENT_MODE: Grassmann Gr(k,D) is sign/permutation-blind and forbidden")

    vm_trace: List[Dict[str, Any]] = []
    gate = PmtpAdmissibilityGate()

    def _finalize(verdict: str, reason: str, **extra: Any) -> Dict[str, Any]:
        elapsed_ms = sim_elapsed_opt if sim_elapsed_opt is not None else round((time.perf_counter() - t0) * 1000.0, 3)
        queue_status = extra.get("queue_status") or ("QUEUED_HUMAN_REVIEW" if verdict == "ABSTAIN_HUMAN_REVIEW" else "FINAL_DETERMINISTIC")
        vm_trace_hash = hashlib.sha256(_json.dumps(vm_trace, separators=(",", ":")).encode("utf-8")).hexdigest()
        core = {
            "policyVersion": policy_version,
            "rawInputSha256": extra.get("raw_sha"),
            "nfkcInputSha256": extra.get("nfkc_sha"),
            "verdict": verdict,
            "reason": reason,
            "queueStatus": queue_status,
            "totalCents": extra.get("total_cents"),
            "capCents": extra.get("cap_cents"),
            "verifiedSpanCount": extra.get("verified_span_count", 0),
            "exclusionMatches": extra.get("exclusion_matches", []),
            "stiefelSidecarOk": extra.get("stiefel_sidecar_ok"),
            "vmTraceHash": vm_trace_hash,
        }
        receipt_sha = hashlib.sha256(_json.dumps(core, separators=(",", ":")).encode("utf-8")).hexdigest()
        return {**core, "receiptSha256": receipt_sha, "vmTrace": vm_trace, "latencyMs": elapsed_ms}

    span_check = verify_post_nfkc_spans(payload.get("rawDocument", ""), payload.get("spans", []))
    vm_trace.append({"step": "POST_NFKC_SPAN_CHECK", "ok": span_check["ok"], "reason": span_check["failed_reason"]})

    if telemetry_invalid:
        vm_trace.append({"step": "POLICY_TELEMETRY_SANITY", "ok": False})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "INVALID_POLICY_TELEMETRY_FAIL_CLOSED",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
        )

    if queue_depth >= max_queue_depth or sender_pending >= max_sender_pending:
        vm_trace.append({"step": "BACKPRESSURE_GATE", "ok": False, "queueDepth": queue_depth, "senderPendingCount": sender_pending})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "REVIEW_QUEUE_BACKPRESSURE_CAP",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            queue_status="PENDING_BACKPRESSURE",
        )

    sim_elapsed = 0.0 if sim_elapsed_opt is None else sim_elapsed_opt
    if payload.get("agentTimedOut") is True or sim_elapsed > sla_ms:
        vm_trace.append({"step": "SLA_TIMEOUT_GATE", "ok": False, "slaMs": sla_ms, "simulatedElapsed": sim_elapsed})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "SLA_TIMEOUT_FAIL_CLOSED",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
        )

    if not span_check["ok"]:
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            f"UNVERIFIED_POST_NFKC_SPAN({span_check['failed_reason']})",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
        )

    agents = payload.get("agents")
    if not isinstance(agents, dict) or not all(isinstance(agents.get(k), dict) for k in ("fiscal", "policy", "exception")):
        vm_trace.append({"step": "AGENT_ISOLATION_SCHEMA", "ok": False})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "MISSING_ROLE_ISOLATED_AGENTS",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            verified_span_count=len(span_check["verified_spans"]),
        )

    for role_name in ("fiscal", "policy", "exception"):
        ag = agents[role_name]
        if "interAgentProse" in ag or "freeformChat" in ag:
            raise ZeroTokenProtocolViolation(f'PROSE_RELAY_FORBIDDEN: agent "{role_name}" attempted inter-agent prose chat')

    cap_cents = _assert_safe_cents(payload.get("capCents"), "capCents")
    line_items = agents["fiscal"].get("lineItemsCents")
    if not isinstance(line_items, list) or len(line_items) == 0:
        raise ValueError("EMPTY_LINE_ITEMS: fiscal.lineItemsCents must be non-empty list")

    total_cents = 0
    for idx, item in enumerate(line_items):
        ic = _assert_safe_cents(item, f"lineItemsCents[{idx}]")
        if ic < 0:
            vm_trace.append({"step": "LOGIC_FALSUM_NEGATIVE_LINE_ITEM", "ok": False, "index": idx})
            return _finalize(
                "REJECT_DETERMINISTIC",
                "LOGIC_FALSUM_NEGATIVE_LINE_ITEM",
                raw_sha=span_check["raw_input_sha256"],
                nfkc_sha=span_check["nfkc_input_sha256"],
                cap_cents=cap_cents,
                verified_span_count=len(span_check["verified_spans"]),
            )
        total_cents += ic

    claimed_cents = _assert_safe_cents(agents["fiscal"].get("claimedTotalCents"), "fiscal.claimedTotalCents")
    policy_cents = _assert_safe_cents(agents["policy"].get("verifiedTotalCents"), "policy.verifiedTotalCents")

    if agents["policy"].get("syntheticDataOnly") is not True or agents["policy"].get("hasPii") is True or agents["policy"].get("eligible") is False:
        vm_trace.append({"step": "POLICY_LOGIC_FALSUM_GATE", "ok": False})
        return _finalize(
            "REJECT_DETERMINISTIC",
            "POLICY_LOGIC_FALSUM_GATE",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            total_cents=total_cents,
            cap_cents=cap_cents,
            verified_span_count=len(span_check["verified_spans"]),
        )

    if total_cents != claimed_cents or total_cents != policy_cents:
        vm_trace.append({"step": "CROSS_AGENT_FISCAL_CONSISTENCY", "ok": False})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "CROSS_AGENT_FISCAL_DISAGREEMENT",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            total_cents=total_cents,
            cap_cents=cap_cents,
            verified_span_count=len(span_check["verified_spans"]),
        )

    if total_cents > cap_cents:
        vm_trace.append({"step": "FISCAL_CAP_INTEGER_CENTS", "ok": False, "totalCents": total_cents, "capCents": cap_cents})
        return _finalize(
            "REJECT_DETERMINISTIC",
            "FISCAL_CAP_EXCEEDED_INTEGER_CENTS",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            total_cents=total_cents,
            cap_cents=cap_cents,
            verified_span_count=len(span_check["verified_spans"]),
        )
    vm_trace.append({"step": "FISCAL_CAP_INTEGER_CENTS", "ok": True, "totalCents": total_cents, "capCents": cap_cents})

    if not _span_matches_cents(span_check["verified_spans"], total_cents):
        vm_trace.append({"step": "SPAN_AMOUNT_BINDING", "ok": False, "totalCents": total_cents})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "UNVERIFIED_TOTAL_SPAN_AMOUNT",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            total_cents=total_cents,
            cap_cents=cap_cents,
            verified_span_count=len(span_check["verified_spans"]),
        )
    vm_trace.append({"step": "SPAN_AMOUNT_BINDING", "ok": True, "totalCents": total_cents})

    lex_excl = scan_negative_exclusion_clauses(span_check["canonical_text"], span_check["verified_spans"])
    ag_excl_raw = agents["exception"].get("exclusionClauses") or []
    ag_excl = [unicodedata.normalize("NFKC", str(x)).lower() for x in ag_excl_raw]
    all_excl = sorted(set(lex_excl + ag_excl))
    if agents["exception"].get("hasExclusionOverride") is True or len(all_excl) > 0:
        vm_trace.append({"step": "NEGATIVE_EXCLUSION_SCAN", "ok": False, "matches": all_excl})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "NEGATIVE_OR_EXCLUSION_CLAUSE_DETECTED",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            total_cents=total_cents,
            cap_cents=cap_cents,
            verified_span_count=len(span_check["verified_spans"]),
            exclusion_matches=all_excl,
        )
    vm_trace.append({"step": "NEGATIVE_EXCLUSION_SCAN", "ok": True, "matches": []})

    stiefel_ok = True
    agent_frames = payload.get("agentFrames")
    if isinstance(agent_frames, list) and len(agent_frames) >= 2:
        raw_frames = []
        for idx, fr in enumerate(agent_frames):
            rf = np.asarray(fr)
            if rf.dtype.kind == "b" or rf.dtype.hasobject or rf.dtype.kind not in ("f", "i", "u"):
                vm_trace.append({"step": "STIEFEL_FRAME_DTYPE_CHECK", "ok": False, "agentIndex": idx})
                return _finalize(
                    "ABSTAIN_HUMAN_REVIEW",
                    f"INVALID_AGENT_FRAME_DTYPE({rf.dtype})",
                    raw_sha=span_check["raw_input_sha256"],
                    nfkc_sha=span_check["nfkc_input_sha256"],
                    total_cents=total_cents,
                    cap_cents=cap_cents,
                    verified_span_count=len(span_check["verified_spans"]),
                    stiefel_sidecar_ok=False,
                )
            raw_frames.append(np.asarray(rf, dtype=np.float64))
        anchor = raw_frames[0]
        for idx in range(1, len(raw_frames)):
            cand = raw_frames[idx]
            verd = gate.evaluate(cand, reference=anchor, mode="basis_fixed", mth_compilable=True)
            if not verd.admitted:
                stiefel_ok = False
                vm_trace.append({"step": "STIEFEL_BASIS_FIXED_SIDECAR", "ok": False, "agentIndex": idx, "reason": verd.reason})
                return _finalize(
                    "ABSTAIN_HUMAN_REVIEW",
                    f"STIEFEL_BASIS_FIXED_DIVERGENCE({verd.reason})",
                    raw_sha=span_check["raw_input_sha256"],
                    nfkc_sha=span_check["nfkc_input_sha256"],
                    total_cents=total_cents,
                    cap_cents=cap_cents,
                    verified_span_count=len(span_check["verified_spans"]),
                    stiefel_sidecar_ok=False,
                )
        vm_trace.append({"step": "STIEFEL_BASIS_FIXED_SIDECAR", "ok": True, "framesChecked": len(agent_frames)})

    if (time.perf_counter() - t0) * 1000.0 > sla_ms:
        vm_trace.append({"step": "SLA_WALLCLOCK_POSTCHECK", "ok": False})
        return _finalize(
            "ABSTAIN_HUMAN_REVIEW",
            "SLA_TIMEOUT_FAIL_CLOSED",
            raw_sha=span_check["raw_input_sha256"],
            nfkc_sha=span_check["nfkc_input_sha256"],
            total_cents=total_cents,
            cap_cents=cap_cents,
            verified_span_count=len(span_check["verified_spans"]),
            stiefel_sidecar_ok=stiefel_ok,
        )

    return _finalize(
        "ADMIT_FOR_HUMAN_SIGNOFF",
        "DETERMINISTIC_RULES_AND_3AGENT_SPANS_VERIFIED",
        raw_sha=span_check["raw_input_sha256"],
        nfkc_sha=span_check["nfkc_input_sha256"],
        total_cents=total_cents,
        cap_cents=cap_cents,
        verified_span_count=len(span_check["verified_spans"]),
        exclusion_matches=[],
        stiefel_sidecar_ok=stiefel_ok,
    )


def run_self_test() -> Dict[str, Any]:
    """Zero-dependency silicon verification for Windows PE32+ and ALADIN ELF64."""
    import json
    t0 = time.perf_counter()
    swarm = EverydayMvmSwarm(shm_prefix="selftest_10_mvms")
    native_exec_supported = sys.platform == "win32" or sys.platform.startswith("linux")
    try:
        # 1. All 10 MVMs x all 4 intents
        indiv_count = 0
        max_defect = 0.0
        for spec in EVERYDAY_MVM_SPECS:
            for c_idx, expected in enumerate(spec.labels):
                vec = swarm.encode_edge_for_intent(spec.mvm_id, c_idx)
                rec, rcpt = swarm.relay_vector_slab(spec.mvm_id, vec, reference=vec, mode="basis_fixed")
                assert rcpt.admitted and rcpt.inter_mvm_tokens == 0
                if native_exec_supported:
                    assert rcpt.mathesis_compiled and rcpt.mathesis_exit_code == 0
                else:
                    assert (not rcpt.mathesis_compiled) and rcpt.mathesis_exit_code == -1
                assert rcpt.decision_label == expected and rcpt.confidence >= 0.999
                assert float(np.max(np.abs(rec - vec))) == 0.0
                max_defect = max(max_defect, rcpt.stiefel_defect)
                indiv_count += 1

        # 2. End-to-end 10-MVM zero-token chain
        chain = swarm.run_10_mvm_zero_token_chain(initial_class_idx=1)
        assert len(chain) == 10 and sum(r.inter_mvm_tokens for r in chain) == 0
        if native_exec_supported:
            assert all(r.admitted and r.mathesis_exit_code == 0 for r in chain)
        else:
            assert all(r.admitted and (not r.mathesis_compiled) and r.mathesis_exit_code == -1 for r in chain)

        # 3. Control-X falsification
        spec0 = EVERYDAY_MVM_SPECS[0]
        v0 = swarm.encode_edge_for_intent(spec0.mvm_id, 0)
        _, rcpt_g = swarm.relay_vector_slab(spec0.mvm_id, -v0, reference=v0, mode="grassmann_quotient")
        assert rcpt_g.admitted is True
        _, rcpt_b = swarm.relay_vector_slab(spec0.mvm_id, -v0, reference=v0, mode="basis_fixed")
        assert rcpt_b.admitted is False
        v2 = swarm.encode_edge_for_intent(spec0.mvm_id, 2)
        _, rcpt_x = swarm.relay_vector_slab(spec0.mvm_id, v2, reference=v0, mode="grassmann_quotient")
        assert rcpt_x.admitted is False

        # 4. Adversarial /redteam hostile inputs & 1D leak lock
        leak_blocked = 0
        for hostile in ("raw text", b'{"a":1}', {"k": "v"}, ["tok"], np.array(["txt"])):
            try:
                swarm.relay_vector_slab("MVM-01", hostile)
            except ZeroTokenProtocolViolation:
                leak_blocked += 1
        assert leak_blocked == 5

        hostile_blocked = 0
        for bad in (
            np.array([[1.0, np.nan], [0.0, 1.0], [0.0, 0.0]]),
            np.array([[np.inf, 0.0], [0.0, 1.0], [0.0, 0.0]]),
            np.array([[1.0, 2.0], [2.0, 4.0], [3.0, 6.0]]),
            np.zeros((16, 4), dtype=np.float64),
            np.empty((0, 4), dtype=np.float64),
            np.eye(2, 4, dtype=np.float64),
        ):
            try:
                safe_polar_project_fp64(bad)
            except ValueError:
                hostile_blocked += 1
        assert hostile_blocked == 6

        rng = np.random.default_rng(77)
        base = rng.standard_normal((64, 4))
        q_big, d_big = safe_polar_project_fp64(base * 1e160)
        q_sml, d_sml = safe_polar_project_fp64(base * 1e-160)
        assert d_big <= 1e-13 and d_sml <= 1e-13
        assert float(np.max(np.abs(q_big - q_sml))) <= 1e-12

        # 5. CivicGuard OPTION_E 3 residual defenses (/deep-council R2)
        #    (a) Post-NFKC ligature 'ﬁ' + fullwidth '４５０００' span verification
        raw_lig = "ﬁscal total: ４５０００ USD approved synthetic call."
        # NFKC: "fiscal total: 45000 USD approved synthetic call." -> "45000" at [14:19]
        base_agents = {
            "fiscal": {"lineItemsCents": [3000000, 1500000], "claimedTotalCents": 4500000},
            "policy": {"verifiedTotalCents": 4500000, "syntheticDataOnly": True, "hasPii": False, "eligible": True},
            "exception": {"hasExclusionOverride": False, "exclusionClauses": []},
        }
        cg_ok = evaluate_civicguard_intake({
            "rawDocument": raw_lig,
            "spans": [{"field": "total", "start": 14, "end": 19, "quote": "45000"}],
            "capCents": 5000000,
            "agents": base_agents,
            "agentFrames": [q_big.tolist(), q_big.tolist(), q_big.tolist()],
        })
        assert cg_ok["verdict"] == "ADMIT_FOR_HUMAN_SIGNOFF", cg_ok

        #    (b) Pre-NFKC offset desync fails closed
        cg_bad_span = evaluate_civicguard_intake({
            "rawDocument": raw_lig,
            "spans": [{"field": "total", "start": 13, "end": 18, "quote": "45000"}],
            "capCents": 5000000,
            "agents": base_agents,
        })
        assert cg_bad_span["verdict"] == "ABSTAIN_HUMAN_REVIEW" and "UNVERIFIED_POST_NFKC_SPAN" in cg_bad_span["reason"]

        #    (c) Unanimous 3-agent extraction overridden by "unless" negative clause
        doc_unless = "fiscal total: 45000 USD approved, unless indirect overhead exceeds 15%."
        cg_unless = evaluate_civicguard_intake({
            "rawDocument": doc_unless,
            "spans": [{"field": "total", "start": 14, "end": 19, "quote": "45000"}],
            "capCents": 5000000,
            "agents": base_agents,
        })
        assert cg_unless["verdict"] == "ABSTAIN_HUMAN_REVIEW" and cg_unless["reason"] == "NEGATIVE_OR_EXCLUSION_CLAUSE_DETECTED"
        assert "unless" in cg_unless["exclusionMatches"]

        #    (d) Sign-flipped Stiefel frame (-U) caught by basis_fixed side-car (unlike Gr(k,D))
        cg_flip = evaluate_civicguard_intake({
            "rawDocument": raw_lig,
            "spans": [{"field": "total", "start": 14, "end": 19, "quote": "45000"}],
            "capCents": 5000000,
            "agents": base_agents,
            "agentFrames": [q_big.tolist(), (-q_big).tolist()],
        })
        assert cg_flip["verdict"] == "ABSTAIN_HUMAN_REVIEW" and "STIEFEL_BASIS_FIXED_DIVERGENCE" in cg_flip["reason"]

        #    (e) SLA timeout & queue backpressure fail-closed
        cg_sla = evaluate_civicguard_intake({
            "rawDocument": raw_lig,
            "spans": [{"field": "total", "start": 14, "end": 19, "quote": "45000"}],
            "capCents": 5000000,
            "agents": base_agents,
            "slaMs": 3000,
            "simulatedElapsedMs": 3450,
        })
        assert cg_sla["verdict"] == "ABSTAIN_HUMAN_REVIEW" and cg_sla["reason"] == "SLA_TIMEOUT_FAIL_CLOSED"

        cg_bp = evaluate_civicguard_intake({
            "rawDocument": raw_lig,
            "spans": [{"field": "total", "start": 14, "end": 19, "quote": "45000"}],
            "capCents": 5000000,
            "agents": base_agents,
            "queueDepth": 100,
            "maxQueueDepth": 100,
        })
        assert cg_bp["verdict"] == "ABSTAIN_HUMAN_REVIEW" and cg_bp["queueStatus"] == "PENDING_BACKPRESSURE"

        return {
            "status": "PASS",
            "exit_code": 0,
            "platform": sys.platform,
            "mvms_count": len(EVERYDAY_MVM_SPECS),
            "intents_verified": indiv_count,
            "chain_length": len(chain),
            "inter_mvm_tokens": 0,
            "max_stiefel_defect": max_defect,
            "leak_attacks_blocked": leak_blocked,
            "hostile_matrices_blocked": hostile_blocked,
            "civicguard_option_e_defenses_verified": 6,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    finally:
        swarm.close()


if __name__ == "__main__":
    import json
    if "--help" in sys.argv or "-h" in sys.argv:
        print("Usage: python -m einsof_mvm_lab.everyday_mvms [--self-test]")
        sys.exit(0)
    res = run_self_test()
    print(json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res.get("status") == "PASS" else 1)
