#!/usr/bin/env python3
"""
tests/test_redteam_council_20261216.py — Silicon Verification of /deep-council Option B Fixes
=============================================================================================
Validates every surgical fix approved by the 8/8 /deep-council consensus (2026-12-16):
  1. Helena pre-scaled unit retraction avoids intermediate DBL_MAX overflow -> NaN.
  2. Legacy `src/pmtp_stiefel.py::project_to_spherical` rejects NaN/Inf fail-closed & handles huge finite vectors.
  3. Rust `pmtp_siphash24_u64_checked` rejects NULL `key_ptr` fail-closed (`rc != 0`).
  4. `PmtpReplayWindow` + `verify_atelier_slab_anti_replay` blocks replayed/stale sequence slabs & epoch mismatch.
  5. `tools/audit_silicon_docstrings.py` passes all critical symbols (`Exit Code 0`).
"""

import ctypes
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_helena_huge_finite_unit_retract_no_nan():
    import polydim.transport.helena_carrier as hc

    vec = np.array([1.5e308, 1.5e308], dtype=np.float64)
    # True L2 norm overflows FP64 -> neumaier_norm_fp64 reports inf,
    # whereas unit direction retraction MUST remain finite on S^1.
    for use_dll in (True, False):
        orig = hc._HELENA_AVX2
        if not use_dll:
            hc._HELENA_AVX2 = None
        try:
            nrm = hc.neumaier_norm_fp64(vec)
            assert math.isinf(nrm)
            u = hc.neumaier_unit_retract(vec)
            assert np.all(np.isfinite(u))
            assert np.allclose(u, np.array([1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0)]), atol=1e-15)
            assert abs(float(np.linalg.norm(u)) - 1.0) <= 1e-15
        finally:
            hc._HELENA_AVX2 = orig

    for bad in (np.array([np.nan, 1.0]), np.array([np.inf, 1.0]), np.array([0.0, 0.0])):
        with pytest.raises(ValueError):
            hc.neumaier_unit_retract(bad)


def test_legacy_project_to_spherical_fail_closed():
    from src.pmtp_stiefel import PmtpStiefelAdapter

    adapter = PmtpStiefelAdapter(dim_source=8, dim_latent=4, seed=42)
    with pytest.raises(ValueError):
        adapter.project_to_spherical(np.array([np.nan] + [0.0] * 7, dtype=np.float64))
    with pytest.raises(ValueError):
        adapter.project_to_spherical(np.array([np.inf] + [0.0] * 7, dtype=np.float64))

    u_zero, rho_zero = adapter.project_to_spherical(np.zeros(8, dtype=np.float64))
    assert rho_zero == 0.0 and np.all(u_zero == 0.0)

    huge = np.full(8, 1.5e308, dtype=np.float64)
    # If z_raw overflows to inf, reject fail-closed; if finite, must return finite unit direction
    try:
        u_huge, _rho_huge = adapter.project_to_spherical(huge)
        assert np.all(np.isfinite(u_huge))
    except ValueError:
        pass


def test_siphash_checked_null_key_fails_closed():
    from pmtp.pmtp_types import is_native_siphash_loaded, siphash24_u64

    key16 = b"0123456789abcdef"
    payload = b"stiefel_manifold_payload"
    expected_tag = siphash24_u64(key16, payload)
    assert isinstance(expected_tag, int)

    with pytest.raises(ValueError):
        siphash24_u64(b"short", payload)

    if is_native_siphash_loaded():
        for name in ("atelier_siphash_v2.dll", "atelier_siphash.dll"):
            dll_path = REPO_ROOT / "pmtp" / name
            if dll_path.exists():
                lib = ctypes.CDLL(str(dll_path))
                fn_checked = getattr(lib, "pmtp_siphash24_u64_checked", None)
                if fn_checked is None:
                    continue
                fn_checked.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint64)]
                fn_checked.restype = ctypes.c_int32

                out_tag = ctypes.c_uint64(0)
                rc_null = fn_checked(None, payload, len(payload), ctypes.byref(out_tag))
                assert rc_null == -1

                rc_ok = fn_checked(key16, payload, len(payload), ctypes.byref(out_tag))
                assert rc_ok == 0
                assert out_tag.value == expected_tag
                break


def test_atelier_anti_replay_window():
    from pmtp.pmtp_types import (
        PmtpReplayWindow,
        derive_pmtp_key16,
        pack_atelier_slab,
        verify_atelier_slab_anti_replay,
    )

    key16 = derive_pmtp_key16(b"polydim_replay_test_key")
    payload = np.eye(4, dtype=np.float64).tobytes()
    win = PmtpReplayWindow()

    slab1 = pack_atelier_slab(payload, D=4, k=4, auth_key16=key16, heartbeat_ns=1001, sequence=1)
    slab2 = pack_atelier_slab(payload, D=4, k=4, auth_key16=key16, heartbeat_ns=1001, sequence=2)
    slab_new_epoch = pack_atelier_slab(payload, D=4, k=4, auth_key16=key16, heartbeat_ns=2002, sequence=1)

    ok1, _hdr1, msg1 = verify_atelier_slab_anti_replay(slab1, key16, win, channel_id="ch0", expected_epoch_nonce=1001)
    assert ok1 and msg1 == "ATELIER_SLAB_AUTHENTICATED_FRESH"

    # Exact replay MUST fail
    ok_rep, _hrep, msg_rep = verify_atelier_slab_anti_replay(slab1, key16, win, channel_id="ch0", expected_epoch_nonce=1001)
    assert not ok_rep and "REJECTED_REPLAY" in msg_rep

    # Monotonic increment MUST pass
    ok2, _hdr2, _ = verify_atelier_slab_anti_replay(slab2, key16, win, channel_id="ch0", expected_epoch_nonce=1001)
    assert ok2

    # Wrong expected epoch MUST fail
    ok_ep, _hep, msg_ep = verify_atelier_slab_anti_replay(slab2, key16, win, channel_id="ch0", expected_epoch_nonce=9999)
    assert not ok_ep and "REJECTED_EPOCH_MISMATCH" in msg_ep

    # Explicit epoch rotation succeeds, and retired epoch 1001 cannot be re-opened
    ok_rot, _, _ = verify_atelier_slab_anti_replay(slab_new_epoch, key16, win, channel_id="ch0", expected_epoch_nonce=2002)
    assert ok_rot
    ok_old_ep, _, _ = verify_atelier_slab_anti_replay(slab2, key16, win, channel_id="ch0", expected_epoch_nonce=1001)
    assert not ok_old_ep


def test_silicon_docstring_contract_audit():
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "audit_silicon_docstrings.py")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
