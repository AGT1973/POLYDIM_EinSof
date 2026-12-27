# -*- coding: utf-8 -*-
"""Adversarial Red-Team Tests for Audited Remediations (Topics 1..8)."""

import json
import sys
from pathlib import Path
import numpy as np
import pytest
from pmtp.pmtp_stiefel import PmtpStiefelAdapter

LAB_DIR = Path(__file__).resolve().parent.parent / "einsof_mvm_lab"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))
from progressive_tasks import (
    L5_DATASET,
    _verify_l5_report,
    _verify_safe_stiefel_code,
    evaluate_audit_ops_declarative,
)


def test_topic1_kvmark_honest_integrity_and_channel_binding():
    rng = np.random.default_rng(20261206)
    W, _, _, _ = PmtpStiefelAdapter.polar_safe_v2(rng.standard_normal((64, 4)))
    nonce = b"slab_nonce_01"
    key = b"secret_shm_key_32_bytes_minimum!"

    sig = PmtpStiefelAdapter.kvmark_fragile_signature(
        W, channel_tag="SHM_DIRECT", slab_nonce=nonce, auth_key=key
    )
    ok, msg = PmtpStiefelAdapter.verify_kvmark_fragile(
        W, sig, channel_tag="SHM_DIRECT", slab_nonce=nonce, auth_key=key
    )
    assert ok is True and msg == "VERIFIED_BIT_EXACT_COPY"

    # 1. Channel provenance mismatch (e.g., 1D JSON channel) MUST fail
    ok_chan, msg_chan = PmtpStiefelAdapter.verify_kvmark_fragile(
        W, sig, channel_tag="JSON_1D", slab_nonce=nonce, auth_key=key
    )
    assert ok_chan is False and msg_chan == "BIT_INTEGRITY_OR_CHANNEL_MISMATCH"

    # 2. Lossy serialization (%.6f, float32) MUST fail
    W_6f = np.array(json.loads(json.dumps([[round(float(x), 6) for x in row] for row in W])), dtype=np.float64)
    ok_6f, _ = PmtpStiefelAdapter.verify_kvmark_fragile(
        W_6f, sig, channel_tag="SHM_DIRECT", slab_nonce=nonce, auth_key=key
    )
    assert ok_6f is False

    W_f32 = W.astype(np.float32).astype(np.float64)
    ok_32, _ = PmtpStiefelAdapter.verify_kvmark_fragile(
        W_f32, sig, channel_tag="SHM_DIRECT", slab_nonce=nonce, auth_key=key
    )
    assert ok_32 is False

    # 3. Shape-flattening collapse (64,4) -> (256,) MUST fail
    ok_flat, _ = PmtpStiefelAdapter.verify_kvmark_fragile(
        W.reshape(-1), sig, channel_tag="SHM_DIRECT", slab_nonce=nonce, auth_key=key
    )
    assert ok_flat is False

    # 4. IEEE-754 edge cases: -0.0 vs +0.0 and subnormal perturbation
    A_pos = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float64)
    A_neg = np.array([[-0.0, 1.0], [1.0, 0.0]], dtype=np.float64)
    sig_pos = PmtpStiefelAdapter.kvmark_fragile_signature(A_pos)
    ok_sign, _ = PmtpStiefelAdapter.verify_kvmark_fragile(A_neg, sig_pos)
    assert ok_sign is False

    sub_a = np.array([[1e-310, 1.0]], dtype=np.float64)
    sub_b = np.array([[2e-310, 1.0]], dtype=np.float64)
    sig_sub = PmtpStiefelAdapter.kvmark_fragile_signature(sub_a)
    ok_sub, _ = PmtpStiefelAdapter.verify_kvmark_fragile(sub_b, sig_sub)
    assert ok_sub is False


def test_topic2_declarative_l5_and_ast_sandbox_isolation():
    # 1. Declarative JSON-schema L5 evaluation (zero exec()) matches exact ground truth
    prog = {
        "quarantine_if_nonfinite_fields": ["budget", "spent"],
        "sum_fields": ["budget", "spent"],
        "over_budget_rule": {"lhs": "spent", "op": "gt", "rhs": "budget"},
    }
    report = evaluate_audit_ops_declarative(prog, L5_DATASET)
    assert _verify_l5_report(report) == (5, 5)

    # Unsupported field or op must fail closed
    with pytest.raises(ValueError):
        evaluate_audit_ops_declarative(
            {
                "quarantine_if_nonfinite_fields": ["__class__"],
                "sum_fields": ["budget"],
                "over_budget_rule": {"lhs": "spent", "op": "gt", "rhs": "budget"},
            },
            L5_DATASET,
        )

    # 2. Adversarial payloads in L4 code verifier MUST be blocked before execution
    hostile_payloads = [
        "import os\ndef safe_stiefel_retract(m): return os.environ",
        "def safe_stiefel_retract(m): return eval('1+1')",
        "def safe_stiefel_retract(m): return ().__class__.__bases__",
        "def safe_stiefel_retract(m): return open('/etc/passwd').read()",
    ]
    for bad_code in hostile_payloads:
        passed, total, errs = _verify_safe_stiefel_code(bad_code)
        assert passed == 0 and total == 5
        assert errs and "AST/sandbox error" in errs[0]


def test_topic4_polar_safe_v2_exact_kappa_reporting():
    rng = np.random.default_rng(20261207)
    for D, r, k_target in [(512, 4, 1.5), (1024, 8, 2.0), (2048, 16, 5.0), (512, 8, 100.0)]:
        U, _ = np.linalg.qr(rng.standard_normal((D, r)))
        V, _ = np.linalg.qr(rng.standard_normal((r, r)))
        s = np.linspace(1.0, 1.0 / k_target, r)
        X = (U * s) @ V
        Q, kappa_rep, l0, status = PmtpStiefelAdapter.polar_safe_v2(X)
        assert status == "ACCEPTED_QDWH_POLAR"
        assert abs(kappa_rep - k_target) / k_target < 1e-6
        assert float(np.linalg.norm(Q.T @ Q - np.eye(r), ord="fro")) <= 1e-13
        assert 0.0 < l0 <= 1.0

    # Rank-deficient matrix must be rejected accurately
    X_rank_def = np.zeros((32, 4), dtype=np.float64)
    X_rank_def[:, :3] = rng.standard_normal((32, 3))
    _, _, _, st_bad = PmtpStiefelAdapter.polar_safe_v2(X_rank_def)
    assert st_bad.startswith("REJECTED_")


def test_topic5_cayley_woodbury_post_retraction_qr_guard():
    from pmtp.pmtp_riemannian_stiefel import PmtpRiemannianStiefel
    from pmtp.pmtp_admissibility import PmtpAdmissibilityGate

    rng = np.random.default_rng(20261207)
    gate = PmtpAdmissibilityGate()

    # 1. 50 random trials at alpha=1.0 + large step alpha=10.0 must NEVER exceed 1e-13 or fail Gate 2
    for trial in range(50):
        D = int(rng.integers(200, 600))
        r = int(rng.integers(2, 12))
        W0, _ = np.linalg.qr(rng.standard_normal((D, r)))
        G = rng.standard_normal((D, r))
        R = PmtpRiemannianStiefel.cayley_woodbury_retraction(W0, G, alpha=1.0)
        err = float(np.max(np.abs(R.T @ R - np.eye(r))))
        assert err <= 1e-13

    W0, _ = np.linalg.qr(rng.standard_normal((512, 8)))
    G = rng.standard_normal((512, 8))
    R10 = PmtpRiemannianStiefel.cayley_woodbury_retraction(W0, G, alpha=10.0)
    err10 = float(np.max(np.abs(R10.T @ R10 - np.eye(8))))
    assert err10 <= 1e-13
    verdict = gate.evaluate(R10, reference=R10, mode="grassmann_quotient")
    assert verdict.gate2_stiefel_valid is True and verdict.admitted is True

    # 2. NaN/Inf inputs must raise ValueError fail-closed
    with pytest.raises(ValueError):
        PmtpRiemannianStiefel.cayley_woodbury_retraction(W0, G, alpha=float("nan"))
    G_bad = G.copy()
    G_bad[0, 0] = float("inf")
    with pytest.raises(ValueError):
        PmtpRiemannianStiefel.cayley_woodbury_retraction(W0, G_bad, alpha=1.0)


def test_topic6_atelier_abi_cross_language_cpp_to_python(tmp_path: Path):
    import hashlib
    import os
    import subprocess
    from pmtp.pmtp_types import PMTP_MAGIC_NUMBER, verify_atelier_slab_mac64

    cpp_exe = Path(__file__).resolve().parent.parent / "tools" / "atelier_kernel" / "atelier_stiefel_cpp.exe"
    if not cpp_exe.exists():
        msg = "atelier_stiefel_cpp.exe not built on this host"
        if os.environ.get("ATELIER_REQUIRE_SILICON") == "1":
            pytest.fail(msg)
        pytest.skip(msg)

    slab_file = tmp_path / "cross_lang_slab.bin"
    secret = "polydim_cross_lang_test_key"
    key16 = hashlib.sha256(secret.encode("utf-8")).digest()[:16]
    env = dict(os.environ, PMTP_SHM_KEY=secret)
    proc = subprocess.run(
        [str(cpp_exe), "64", "4", "--dump-slab-file", str(slab_file)],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    raw = slab_file.read_bytes()
    ok, hdr = verify_atelier_slab_mac64(raw, key16)
    assert ok is True
    assert hdr.magic == PMTP_MAGIC_NUMBER
    assert hdr.version == 1
    assert hdr.D == 64 and hdr.k == 4
    assert 0.0 <= hdr.isometry_error <= 1e-12
    assert hdr.sequence == 2

    # 1-bit flip in [4..48) MUST fail MAC64 verification
    tampered = bytearray(raw)
    tampered[12] ^= 0x01
    ok_bad, _ = verify_atelier_slab_mac64(bytes(tampered), key16)
    assert ok_bad is False
