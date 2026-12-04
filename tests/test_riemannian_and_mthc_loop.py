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
