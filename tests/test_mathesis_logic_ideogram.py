import pytest
pytestmark = pytest.mark.slow
import platform
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MTHC = ROOT / "mthc.py"


def _can_run_native(target: str) -> bool:
    is_x64 = platform.machine().lower() in ("x86_64", "amd64")
    if target == "win64":
        return sys.platform == "win32" and is_x64
    return sys.platform.startswith("linux") and is_x64


def _compile_and_run(tmp_path: Path, name: str, src: str):
    mth = tmp_path / f"{name}.mth"
    mth.write_text(src, encoding="utf-8")
    target = "win64" if sys.platform == "win32" else "elf64"
    ext = ".exe" if sys.platform == "win32" else ".elf"
    out_bin = tmp_path / f"{name}{ext}"

    comp = subprocess.run(
        [sys.executable, str(MTHC), str(mth), "-t", target, "-o", str(out_bin)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert comp.returncode == 0, f"compile failed: {comp.stderr}\n{comp.stdout}"
    assert out_bin.exists()
    if not _can_run_native(target):
        assert out_bin.read_bytes()[:4] == b"\x7fELF"
        pytest.skip(f"Host {sys.platform}/{platform.machine()} cannot execute native {target} binary; binary layout verified.")

    run = subprocess.run([str(out_bin)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    return comp, run


def test_logic_ideogram_unicode_positive_chain(tmp_path: Path):
    """
    Compila y ejecuta en silicio nativo el Ideograma Lógico-Ortomodular completo:
      - Inicialización de proposiciones unitarias en S^{D-1} (Slabs 0x1000, 0x2000, 0x3000)
      - ¬ (ORTHO_NOT): P_A^perp(B) con verificación hardware <dest, A>^2 <= 1e-26
      - ⊥ (FALSUM_GATE MODE=ORTHO): certifica ortogonalidad real entre A y ¬_A(B)
      - ∧ (MEET_PROJ), ∨ (JOIN_SPAN), → (SASAKI_IMPL), ⊢ (ASSERT_STIEFEL)
    """
    src = (
        "ROT_LIE_SO DEST=0x1000|D=64|K=1\n"
        "SYMPLECTIC_COVARIANT_UK|DEST=0x2000|A=0x1000|D=64|THETA=0.75\n"
        "SYMPLECTIC_COVARIANT_UK|DEST=0x3000|A=0x1000|D=64|THETA=1.35\n"
        "¬|DEST=0x4000|A=0x1000|B=0x2000|D=64\n"
        "⊥|A=0x1000|B=0x4000|D=64|MODE=ORTHO|TAU=1e-20\n"
        "∧|DEST=0x5000|A=0x1000|B=0x2000|D=64\n"
        "∨|DEST=0x6000|A=0x1000|B=0x2000|D=64\n"
        "→|DEST=0x3000|A=0x1000|B=0x2000|D=64\n"
        "⊢|DEST=0x3000|D=64|K=1\n"
        "DIALECTIC_LYAPUNOV|DEST=0x7000|A=0x1000|B=0x2000|D=64|ALPHA=0.75|GAMMA=0.25\n"
        "HALT_EQUILIBRIUM|DEST=0x7000|D=64|K=1\n"
    )
    comp, run = _compile_and_run(tmp_path, "logic_ideogram_pos", src)
    assert "Opcodes:     11" in comp.stdout, comp.stdout
    assert run.returncode == 0, f"Binary failed: {run.stdout} {run.stderr}"
    assert "ORTHO_NOT" in run.stdout
    assert "FALSUM_GATE" in run.stdout
    assert "SASAKI_IMPL" in run.stdout
    assert "EXIT CODE 0" in run.stdout


def test_logic_ortho_not_self_contradiction_collapses_to_falsum(tmp_path: Path):
    """
    A y ¬_A(A): con RETRACT=0 produce complemento nulo exacto (<dest, A>^2 <= 1e-20);
    con RETRACT=1 detecta el colapso al absurdo (⊥) en hardware (Exit Code 1).
    """
    src_zero = (
        "ROT_LIE_SO|DEST=0x1000|D=64|K=1\n"
        "¬|DEST=0x2000|A=0x1000|B=0x1000|D=64|RETRACT=0\n"
        "⊥|A=0x1000|B=0x2000|D=64|MODE=ORTHO|TAU=1e-20\n"
        "HALT_EQUILIBRIUM|DEST=0x1000|D=64|K=1\n"
    )
    _, run_zero = _compile_and_run(tmp_path, "logic_self_ortho_zero", src_zero)
    assert run_zero.returncode == 0, run_zero.stdout

    src_collapse = (
        "ROT_LIE_SO|DEST=0x1000|D=64|K=1\n"
        "¬|DEST=0x2000|A=0x1000|B=0x1000|D=64|RETRACT=1\n"
        "HALT_EQUILIBRIUM|DEST=0x2000|D=64|K=1\n"
    )
    _, run_collapse = _compile_and_run(tmp_path, "logic_self_ortho_fail", src_collapse)
    assert run_collapse.returncode == 1, run_collapse.stdout


def test_logic_falsum_control_x_rejects_collinear_violation(tmp_path: Path):
    """
    Falsación Popperiana Control X:
    Si se afirma ortogonalidad (⊥ MODE=ORTHO) entre dos proposiciones idénticas (A == A),
    el binario DEBE abortar en hardware con Exit Code 1.
    """
    src = (
        "ROT_LIE_SO|DEST=0x1000|D=64|K=1\n"
        "⊥|A=0x1000|B=0x1000|D=64|MODE=ORTHO|TAU=1e-12\n"
        "HALT_EQUILIBRIUM|DEST=0x1000|D=64|K=1\n"
    )
    _, run = _compile_and_run(tmp_path, "logic_control_x_fail", src)
    assert run.returncode == 1, f"Control X FAILED: expected Exit Code 1, got {run.returncode}\n{run.stdout}"


def test_logic_ideogram_elf64_cross_compile(tmp_path: Path):
    """Verifica emisión ELF64 válida con los opcodes del Ideograma Lógico y bucles O(1)."""
    src = (
        "ROT_LIE_SO|DEST=0x1000|D=64|K=1\n"
        "ROT_LIE_SO|DEST=0x2000|D=64|K=1\n"
        "¬|DEST=0x3000|A=0x1000|B=0x2000|D=64\n"
        "⊥|A=0x1000|B=0x3000|D=64|MODE=ORTHO|TAU=1e-20\n"
        "HALT_EQUILIBRIUM|DEST=0x3000|D=64|K=1\n"
    )
    mth = tmp_path / "logic_elf.mth"
    mth.write_text(src, encoding="utf-8")
    out_elf = tmp_path / "logic_elf.elf"
    comp = subprocess.run(
        [sys.executable, str(MTHC), str(mth), "-t", "elf64", "-o", str(out_elf)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert comp.returncode == 0, comp.stderr
    assert "Opcodes:     5" in comp.stdout
    raw = out_elf.read_bytes()
    assert raw[:4] == b"\x7fELF"
    assert len(raw) < 16384
