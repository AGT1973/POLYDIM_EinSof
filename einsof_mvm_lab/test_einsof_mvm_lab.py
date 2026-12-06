#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deterministic Unit & Adversarial Tests for EINSOF-II + MVM Lab
==============================================================
Tests silicon invariants (Stiefel projection, Ghost SHM zero-copy roundtrip,
3-level admissibility fail-closed vetoes, and native Mathesis PE32+ execution)
without depending on LLM randomness.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

LAB_DIR = Path(__file__).resolve().parent
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

from swarm_engine import EinsofMvmSwarmEngine, polar_stiefel_project
from progressive_tasks import _verify_l5_report, _verify_safe_stiefel_code


class _DummyClient:
    active_endpoint = "offline://unit-test"

    def list_models(self):
        return ["glm4:latest", "qwen3:1.7b", "gemma4:e2b", "mathesis-quantum:1.5b", "phi4-mini:latest", "nomic-embed-text:latest"]


def test_polar_stiefel_project_accuracy_and_adversarial():
    rng = np.random.default_rng(123)
    X = rng.standard_normal((128, 8))
    Q, defect = polar_stiefel_project(X)
    assert Q.shape == (128, 8)
    assert defect < 1e-13

    # NaN / Inf / Rank-deficient must be rejected fail-closed
    with pytest.raises(ValueError):
        polar_stiefel_project(np.array([[1.0, np.nan], [0.0, 1.0]]))
    with pytest.raises(ValueError):
        polar_stiefel_project(np.array([[np.inf, 0.0], [0.0, 1.0]]))
    with pytest.raises(ValueError):
        polar_stiefel_project(np.array([[1.0, 0.0], [2.0, 0.0], [3.0, 0.0]]))


def test_ghost_shm_roundtrip_and_admissibility_veto():
    engine = EinsofMvmSwarmEngine(client=_DummyClient(), shm_prefix="test_einsof_mvm")
    try:
        rng = np.random.default_rng(42)
        Q, _ = polar_stiefel_project(rng.standard_normal((64, 4)))
        recovered, rcpt = engine.relay_via_ghost_shm(Q, reference=Q, mode="basis_fixed")
        assert rcpt.admitted is True
        assert rcpt.zero_copy_tokens == 0
        assert rcpt.stiefel_defect < 1e-13
        assert recovered is not None
        assert float(np.max(np.abs(recovered - Q))) == 0.0

        # Non-orthogonal tensor must be rejected by Gate 2
        bad = np.array([[2.0, 1.0], [0.0, 3.0], [1.0, 0.5]], dtype=np.float64)
        rec_bad, rcpt_bad = engine.relay_via_ghost_shm(bad)
        assert rcpt_bad.admitted is False
        assert rec_bad is None
    finally:
        engine.close()


def test_mathesis_native_compile_and_run(tmp_path: Path):
    engine = EinsofMvmSwarmEngine(client=_DummyClient(), shm_prefix="test_mth_exec")
    try:
        ir = (
            "ROT_LIE_SO|DEST=0x1000|D=1024|SAGES=EULER\n"
            "RETRACT_STIEFEL|DEST=0x1000|D=1024\n"
            "COLLAPSE_MMIO|DEST=0x0000|A=0x1000|D=1024\n"
            "HALT_EQUILIBRIUM|DEST=0x1000|D=1024"
        )
        rcpt = engine.compile_and_run_mathesis(ir, work_dir=tmp_path)
        assert rcpt.compiled is True
        assert rcpt.exit_code == 0
    finally:
        engine.close()


def test_l4_and_l5_verifiers():
    good_code = (
        "import numpy as np\n"
        "def safe_stiefel_retract(matrix):\n"
        "    A = np.asarray(matrix, dtype=np.float64)\n"
        "    if A.ndim != 2 or A.size == 0 or A.shape[0] < A.shape[1]:\n"
        "        raise ValueError('bad shape')\n"
        "    if not np.all(np.isfinite(A)):\n"
        "        raise ValueError('non-finite')\n"
        "    U, s, Vt = np.linalg.svd(A, full_matrices=False)\n"
        "    if np.any(s <= 1e-12):\n"
        "        raise ValueError('rank deficient')\n"
        "    return U @ Vt\n"
    )
    p, t, errs = _verify_safe_stiefel_code(good_code)
    assert (p, t, errs) == (5, 5, [])

    c, tot = _verify_l5_report(
        {
            "quarantined_ids": ["OP-04"],
            "valid_count": 4,
            "total_budget": 5500.0,
            "total_spent": 5320.0,
            "over_budget_ids": ["OP-02", "OP-05"],
        }
    )
    assert (c, tot) == (5, 5)
