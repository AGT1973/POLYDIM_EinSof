import pytest
pytestmark = pytest.mark.slow
import json
import platform
import subprocess
import sys
from pathlib import Path

SUITE_ROOT = Path(__file__).resolve().parent.parent
MTHC_PATH = SUITE_ROOT / "mthc.py"


def _can_run_target(target: str) -> bool:
    arch = platform.machine().lower()
    is_x64 = arch in ("x86_64", "amd64")
    if target == "win64":
        return sys.platform == "win32" and is_x64
    return sys.platform.startswith("linux") and is_x64


def test_mthc_stdin_and_native_execution(tmp_path: Path):
    src = (
        "\ufeffRETRACT_STIEFEL_MAT DEST=0x1000|D=64|K=4|REPEAT=10\n"
        "HALT_EQUILIBRIUM DEST=0x1000|D=64|K=4\n"
    )
    out_bin = tmp_path / ("stdin_test.exe" if sys.platform == "win32" else "stdin_test.elf")
    target = "win64" if sys.platform == "win32" else "elf64"
    res = subprocess.run(
        [sys.executable, str(MTHC_PATH), "--stdin", "-t", target, "-o", str(out_bin), "--json"],
        input=src,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    metrics = json.loads(res.stdout)
    assert metrics["exit_code"] == 0
    assert out_bin.exists() and out_bin.stat().st_size > 0

    if not _can_run_target(target):
        assert out_bin.read_bytes()[:4] == b"\x7fELF"
        return

    run_res = subprocess.run([str(out_bin)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    assert run_res.returncode == 0, run_res.stdout + run_res.stderr
    assert "EXIT CODE 0" in run_res.stdout


def test_mthc_batch_jsonl_mode(tmp_path: Path):
    manifest = tmp_path / "batch.jsonl"
    out_dir = tmp_path / "out_bins"
    jobs = [
        {"name": "job0", "source": "RETRACT_STIEFEL_MAT DEST=0x1000|D=64|K=4|REPEAT=5\n"},
        {"name": "job1", "source": "ASSERT_STIEFEL DEST=0x2000|D=64|K=4\nHALT_EQUILIBRIUM DEST=0x2000|D=64|K=4\n"},
    ]
    manifest.write_text("\n".join(json.dumps(j) for j in jobs), encoding="utf-8")
    target = "win64" if sys.platform == "win32" else "elf64"
    res = subprocess.run(
        [
            sys.executable,
            str(MTHC_PATH),
            "--batch",
            str(manifest),
            "--batch-out",
            str(out_dir),
            "-t",
            target,
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    summary = json.loads(res.stdout)
    assert summary["mode"] == "batch"
    assert summary["total"] == 2
    assert summary["succeeded"] == 2
    assert summary["failed"] == 0
    for r in summary["results"]:
        assert Path(r["output"]).exists()


def test_all_repo_mth_programs_compile(tmp_path: Path):
    mth_files = sorted(SUITE_ROOT.rglob("*.mth"))
    assert len(mth_files) >= 19
    manifest = tmp_path / "all_repo_mth.jsonl"
    out_dir = tmp_path / "all_repo_bins"
    jobs = [
        {"name": f"mth_{idx:02d}_{p.stem}", "input": str(p)}
        for idx, p in enumerate(mth_files)
    ]
    manifest.write_text("\n".join(json.dumps(j) for j in jobs), encoding="utf-8")
    target = "win64" if sys.platform == "win32" else "elf64"
    res = subprocess.run(
        [
            sys.executable,
            str(MTHC_PATH),
            "--batch",
            str(manifest),
            "--batch-out",
            str(out_dir),
            "-t",
            target,
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    summary = json.loads(res.stdout)
    assert summary["total"] == len(mth_files)
    assert summary["succeeded"] + summary["failed"] == len(mth_files)
    assert res.returncode == (0 if summary["failed"] == 0 else 1)
    assert summary["succeeded"] >= 10

    unsupported_expected = {"PMTP_TELEPATHY", "PROJECT_GRASSMANN", "CLIFFORD_MULT"}
    for r in summary["results"]:
        if r["exit_code"] == 0:
            assert r["opcodes"] > 0, f"Empty AST in {r}"
            assert Path(r["output"]).exists()
        else:
            err = r.get("error", "")
            assert "UnsupportedAotOpcodeError" in err, f"Unexpected failure in {r}"
            assert any(f"'{op}'" in err for op in unsupported_expected), f"Unexpected opcode in {r}"
            assert not Path(r["output"]).exists(), f"Fail-closed must not emit binary for {r}"
