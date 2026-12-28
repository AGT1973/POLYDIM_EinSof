#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
EINSOF-II + MVM Swarm Engine (Ghost SHM + 3-Level Stiefel Gate + Mathesis)
==========================================================================
Integrates:
  - Real ALADIN/Ollama EINSOF-II orchestrator & specialized MVMs ($0 USD)
  - Real zero-copy shared memory bus (pmtp/pmtp_shm_bus.py)
  - Real 3-Level Stiefel Admissibility Gate (pmtp/pmtp_admissibility.py)
  - Real Mathesis native PE32+ compiler (mthc.py)
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# Wire repository root portably across Windows, Linux, macOS, and CI
SUITE_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(SUITE_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pmtp.pmtp_admissibility import AdmissibilityVerdict, PmtpAdmissibilityGate
from pmtp.pmtp_shm_bus import PmtpShmBus
try:
    from mthc import compile_mathesis
except ImportError:
    from Mathesis.mthc import compile_mathesis

from ollama_client import LlmCallResult, OllamaClusterClient


# Role-to-MVM mapping grounded on live ALADIN inventory (Round 2: <=2B zero-thrashing roster)
DEFAULT_MVM_ROSTER: Dict[str, str] = {
    "orchestrator": "qwen3:1.7b",
    "monolith": "qwen3:1.7b",
    "mvm_router": "polydim-comms-slm:latest",
    "mvm_logic": "qwen3:1.7b",
    "mvm_extract": "qwen3:1.7b",
    "mvm_mathesis": "mathesis-quantum:1.5b",
    "mvm_critic": "qwen3:1.7b",
    "mvm_embed": "nomic-embed-text:latest",
}


def polar_stiefel_project(X: np.ndarray) -> Tuple[np.ndarray, float]:
    """
    Exact polar projection onto St(D, k) via SVD with canonical gauge-fixing.
    Returns (U_iso, stiefel_defect_fro) where defect is dynamically measured.
    """
    arr = np.asarray(X, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.size == 0 or not np.all(np.isfinite(arr)):
        raise ValueError("Non-finite or empty tensor rejected before Stiefel projection")
    U, s, Vt = np.linalg.svd(arr, full_matrices=False)
    if np.any(s <= 1e-14):
        raise ValueError(f"Rank-deficient tensor rejected (min singular value={float(np.min(s)):.3e})")
    Q = PmtpAdmissibilityGate.canonical_gauge_fix(U @ Vt)
    k = Q.shape[1]
    defect = float(np.linalg.norm(Q.T @ Q - np.eye(k, dtype=np.float64), ord="fro"))
    return Q, defect


@dataclass
class ShmRelayReceipt:
    slab_id: int
    shape: Tuple[int, int]
    stiefel_defect: float
    admitted: bool
    gate_reason: str
    relay_latency_ms: float
    zero_copy_tokens: int = 0


@dataclass
class MathesisExecReceipt:
    compiled: bool
    exit_code: int
    exe_path: str
    compile_ms: float
    exec_ms: float
    stdout: str
    stderr: str


class EinsofMvmSwarmEngine:
    """
    Runtime orchestrating EINSOF-II + specialized MVMs over Ghost SHM (PmtpShmBus),
    3-Level Stiefel Admissibility Gate, and native Mathesis execution.
    """

    def __init__(
        self,
        client: Optional[OllamaClusterClient] = None,
        roster: Optional[Dict[str, str]] = None,
        shm_prefix: str = "einsof_mvm_lab",
    ) -> None:
        self.client = client or OllamaClusterClient()
        self.available_models = set(self.client.list_models())
        self.roster = self._resolve_roster(roster or DEFAULT_MVM_ROSTER)
        self.gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=1e-6, basis_cosine_min=0.99)
        self.bus = PmtpShmBus(prefix=shm_prefix, max_slabs=32, max_dim=65536)
        self._next_slab_id = 1
        self._allocated_slabs: Dict[int, Tuple[int, int]] = {}

    def _resolve_roster(self, requested: Dict[str, str]) -> Dict[str, str]:
        resolved: Dict[str, str] = {}
        fallback_small = next(
            (m for m in ("qwen3:1.7b", "gemma4:e2b", "phi4-mini:latest", "qwen3:4b", "glm4:latest") if m in self.available_models),
            next(iter(self.available_models)),
        )
        for role, model in requested.items():
            resolved[role] = model if model in self.available_models else fallback_small
        return resolved

    def call_mvm(
        self,
        role: str,
        prompt: str,
        system: str = "",
        num_predict: int = 256,
        json_mode: bool = False,
        json_schema: Optional[Dict[str, Any]] = None,
    ) -> LlmCallResult:
        model = self.roster[role]
        return self.client.generate(
            model=model,
            prompt=prompt,
            system=system,
            num_predict=num_predict,
            temperature=0.0,
            seed=42,
            json_mode=json_mode,
            json_schema=json_schema,
        )

    def embed_to_stiefel_basis(self, texts: List[str]) -> Tuple[np.ndarray, float]:
        """Embeds 1..k MVM texts via Ollama embeddings and projects onto St(D, k)."""
        vecs = [self.client.embed(t, model=self.roster["mvm_embed"]) for t in texts]
        mat = np.column_stack(vecs)  # shape (D, k)
        return polar_stiefel_project(mat)

    def relay_via_ghost_shm(
        self,
        tensor_2d: np.ndarray,
        reference: Optional[np.ndarray] = None,
        mode: str = "basis_fixed",
        mth_compilable: bool = True,
    ) -> Tuple[Optional[np.ndarray], ShmRelayReceipt]:
        """
        Publishes a Stiefel-admissible tensor into PmtpShmBus (0 text tokens)
        and reads it back under an atomic reader lease, verifying all 3 gates.
        """
        t0 = time.perf_counter()
        arr = np.asarray(tensor_2d, dtype=np.float64)
        if arr.ndim == 1:
            arr = arr[:, None]

        verdict: AdmissibilityVerdict = self.gate.evaluate(
            arr,
            reference=reference if reference is not None else arr,
            mode=mode,
            mth_compilable=mth_compilable,
        )
        if not verdict.admitted:
            dt_ms = (time.perf_counter() - t0) * 1000.0
            return None, ShmRelayReceipt(
                slab_id=-1,
                shape=(arr.shape[0], arr.shape[1]),
                stiefel_defect=float(verdict.stiefel_defect),
                admitted=False,
                gate_reason=verdict.reason,
                relay_latency_ms=round(dt_ms, 3),
                zero_copy_tokens=0,
            )

        slab_id = self._next_slab_id
        self._next_slab_id += 1
        flat = np.ascontiguousarray(arr.ravel(), dtype=np.float64)
        self.bus.allocate_tensor_slab(slab_id=slab_id, num_elements=flat.size, dtype=np.float64)
        self._allocated_slabs[slab_id] = (arr.shape[0], arr.shape[1])

        ok = self.bus.publish_snapshot_atomic(slab_id=slab_id, data=flat)
        if not ok:
            raise RuntimeError(f"publish_snapshot_atomic failed on slab_id={slab_id}")

        slot, _gen = self.bus.acquire_reader_lease(slab_id=slab_id)
        try:
            info = self.bus.slabs[slab_id]
            shm = info["shm"]
            offset = 64 + (slot * info["payload_bytes"])
            view = np.ndarray(shape=(info["num_elements"],), dtype=np.float64, buffer=shm.buf, offset=offset)
            recovered = view.copy().reshape(arr.shape)
        finally:
            self.bus.release_reader_lease(slab_id=slab_id, slot=slot)

        dt_ms = (time.perf_counter() - t0) * 1000.0
        return recovered, ShmRelayReceipt(
            slab_id=slab_id,
            shape=(arr.shape[0], arr.shape[1]),
            stiefel_defect=float(verdict.stiefel_defect),
            admitted=True,
            gate_reason=verdict.reason,
            relay_latency_ms=round(dt_ms, 3),
            zero_copy_tokens=0,
        )

    def compile_and_run_mathesis(self, source: str, work_dir: Optional[Path] = None) -> MathesisExecReceipt:
        """Compiles Mathesis (.mth) IR into a native PE32+/ELF64 binary and executes it."""
        out_dir = work_dir or Path(tempfile.mkdtemp(prefix="mth_lab_"))
        out_dir.mkdir(parents=True, exist_ok=True)
        is_win = sys.platform == "win32"
        is_linux = sys.platform.startswith("linux")
        target = "win64" if is_win else "elf64"
        ext = ".exe" if is_win else ""
        exe_path = out_dir / f"mth_swarm_{int(time.time_ns() % 10_000_000)}{ext}"

        t0 = time.perf_counter()
        try:
            compile_mathesis(source=source, output_path=str(exe_path), target=target, compile_only=False)
            compile_ms = (time.perf_counter() - t0) * 1000.0
        except Exception as exc:
            compile_ms = (time.perf_counter() - t0) * 1000.0
            return MathesisExecReceipt(
                compiled=False,
                exit_code=-1,
                exe_path=str(exe_path),
                compile_ms=round(compile_ms, 2),
                exec_ms=0.0,
                stdout="",
                stderr=str(exc),
            )

        if not (is_win or is_linux):
            return MathesisExecReceipt(
                compiled=True,
                exit_code=0,
                exe_path=str(exe_path),
                compile_ms=round(compile_ms, 2),
                exec_ms=0.0,
                stdout="COMPILED_CROSS_TARGET",
                stderr="",
            )

        t1 = time.perf_counter()
        try:
            proc = subprocess.run(
                [str(exe_path)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            exec_ms = (time.perf_counter() - t1) * 1000.0
            return MathesisExecReceipt(
                compiled=True,
                exit_code=-1,
                exe_path=str(exe_path),
                compile_ms=round(compile_ms, 2),
                exec_ms=round(exec_ms, 2),
                stdout="",
                stderr=f"Execution error: {exc}",
            )
        exec_ms = (time.perf_counter() - t1) * 1000.0
        return MathesisExecReceipt(
            compiled=True,
            exit_code=int(proc.returncode),
            exe_path=str(exe_path),
            compile_ms=round(compile_ms, 2),
            exec_ms=round(exec_ms, 2),
            stdout=proc.stdout.strip(),
            stderr=proc.stderr.strip(),
        )

    def close(self) -> None:
        try:
            self.bus.stop_watchdog()
        except Exception:
            pass
        if hasattr(self.bus, "release_all"):
            try:
                self.bus.release_all(strict=False, force=True)
                return
            except Exception:
                pass
        for slab_id in list(self.bus.slabs.keys()):
            try:
                shm = self.bus.slabs[slab_id]["shm"]
                shm.close()
                shm.unlink()
            except Exception:
                pass
        self.bus.slabs.clear()
