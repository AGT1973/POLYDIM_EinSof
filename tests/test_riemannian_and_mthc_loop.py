import pytest
pytestmark = pytest.mark.slow
import os
import subprocess
import sys
import numpy as np
from pathlib import Path
from pmtp.pmtp_riemannian_stiefel import PmtpRiemannianStiefel


def test_t2_riemannian_step_with_decoupled_scale():
    rng = np.random.default_rng(20261203)
    Q, _ = np.linalg.qr(rng.standard_normal((32, 4)))
    scale = np.ones(4, dtype=np.float64)
    mom = np.zeros_like(Q)

    for _ in range(25):
        grad_Q = rng.standard_normal((32, 4))
        grad_scale = rng.standard_normal(4) * 0.1
        Q, scale, mom, tag = PmtpRiemannianStiefel.riemannian_step_with_decoupled_scale(
            Q, scale, grad_Q, grad_scale, mom, lr_Q=1e-2, lr_scale=1e-2, weight_decay_scale=1e-2
        )
        defect = PmtpRiemannianStiefel.measure_defect(Q)
        assert defect <= 2e-15, f"Stiefel defect exceeded: {defect}"
        assert "CAYLEY" in tag or "QR" in tag
    assert not np.allclose(scale, np.ones(4))


def test_cayley_woodbury_first_order_retraction_and_edelman_edge_cases():
    """Verifica d/dalpha R_W(0)[Delta] == Delta (incluso puramente vertical) y edelman_geodesic en D<2r y rango deficiente."""
    rng = np.random.default_rng(20261207)
    W, _ = np.linalg.qr(rng.standard_normal((16, 4)))

    # 1. Dirección puramente vertical Delta = W @ B (B antisimétrica): antes duplicaba la derivada a 2 * Delta
    M_raw = rng.standard_normal((4, 4))
    B_skew = 0.5 * (M_raw - M_raw.T)
    Delta_vert = W @ B_skew
    eps = 1e-7
    R_plus = PmtpRiemannianStiefel.cayley_woodbury_retraction(W, Delta_vert, alpha=eps)
    R_minus = PmtpRiemannianStiefel.cayley_woodbury_retraction(W, Delta_vert, alpha=-eps)
    deriv_num = (R_plus - R_minus) / (2.0 * eps)
    assert np.max(np.abs(deriv_num - Delta_vert)) <= 1e-8
    assert PmtpRiemannianStiefel.measure_defect(R_plus) <= 1e-14

    # 2. Dirección mixta vertical + horizontal
    Delta_mix = PmtpRiemannianStiefel.project_tangent(W, rng.standard_normal((16, 4)))
    Rp = PmtpRiemannianStiefel.cayley_woodbury_retraction(W, Delta_mix, alpha=eps)
    Rm = PmtpRiemannianStiefel.cayley_woodbury_retraction(W, Delta_mix, alpha=-eps)
    assert np.max(np.abs((Rp - Rm) / (2.0 * eps) - Delta_mix)) <= 1e-8

    # 3. edelman_geodesic con Delta no tangente, D < 2r (D=6, r=4), D == r (SO(4)) y columna normal nula
    W_small, _ = np.linalg.qr(rng.standard_normal((6, 4)))
    raw_nontangent = rng.standard_normal((6, 4))
    G1 = PmtpRiemannianStiefel.edelman_geodesic(W_small, raw_nontangent, t=0.7)
    assert PmtpRiemannianStiefel.measure_defect(G1) <= 1e-13

    W_sq, _ = np.linalg.qr(rng.standard_normal((4, 4)))
    G2 = PmtpRiemannianStiefel.edelman_geodesic(W_sq, rng.standard_normal((4, 4)), t=0.5)
    assert PmtpRiemannianStiefel.measure_defect(G2) <= 1e-13

    Delta_rank1 = np.zeros((16, 4))
    Delta_rank1[:, 1] = rng.standard_normal(16)
    G3 = PmtpRiemannianStiefel.edelman_geodesic(W, Delta_rank1, t=1.0)
    assert PmtpRiemannianStiefel.measure_defect(G3) <= 1e-13


def test_t3_mthc_native_repeat_5000_o1_binary(tmp_path: Path):
    mth_src = (
        "RETRACT_STIEFEL_MAT DEST=0x1000|D=64|K=4|REPEAT=5000\n"
        "HALT_EQUILIBRIUM DEST=0x1000|D=64|K=4\n"
    )
    mth_file = tmp_path / "loop_5000.mth"
    mth_file.write_text(mth_src, encoding="utf-8")

    mthc_path = Path(__file__).resolve().parent.parent / "mthc.py"
    if sys.platform == "win32":
        out_bin = tmp_path / "loop_5000.exe"
        target = "win64"
        cmd = [sys.executable, str(mthc_path), str(mth_file), "-o", str(out_bin)]
    else:
        out_bin = tmp_path / "loop_5000.elf"
        target = "elf64"
        cmd = [sys.executable, str(mthc_path), str(mth_file), "-t", "elf64", "-o", str(out_bin)]

    comp = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert comp.returncode == 0, f"mthc failed: {comp.stderr}"
    assert out_bin.exists()
    assert out_bin.stat().st_size < 16384, f"Binary not O(1) size: {out_bin.stat().st_size}"

    import platform
    is_x64 = platform.machine().lower() in ("x86_64", "amd64")
    if (target == "elf64" and not (sys.platform.startswith("linux") and is_x64)):
        assert out_bin.read_bytes()[:4] == b"\x7fELF"
        return

    run_res = subprocess.run([str(out_bin)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    assert run_res.returncode == 0, f"Native binary failed: {run_res.stdout} {run_res.stderr}"
    assert "EXIT CODE 0" in run_res.stdout
