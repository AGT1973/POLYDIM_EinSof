#!/usr/bin/env python3
"""
Fail-closed onboarding contract, anti-drift, and Red-Team ZIP extraction tests.

Validates:
1. Canonical LF SHA-256 hashes in ENTRY_CONTRACT.yaml match files on disk.
2. Zero forbidden stale markers across canonical onboarding docs and local Drive mirrors (if mounted).
3. Tier 0 onboarding commands (hello_polydim, everyday_mvms --self-test, audit_zero_trust_ast) exit 0.
4. Adversarial ZIP attacks (Zip-Slip '/', '\\', drive/UNC, ADS ':', POSIX symlinks, Windows reparse points,
   SHA-256 mismatch, and decompressed byte cap) are rejected by pmtp/safe_zip.py.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtp.safe_zip import UnsafeArchiveError, safe_extract_zip  # noqa: E402

ONBOARDING_DOCS = [
    "README.md",
    "README_FIRST_4_AI.md",
    "README_FOR_AI.md",
    "AGENT_BOOTSTRAP.md",
    "INSTALL_AND_COMPILE.md",
    ".agents/skills/polydim-cowork-install/SKILL.md",
    "docs/PROMPT_ALUMNO_1_CLIC_ES.md",
    "docs/SKILL_ALUMNO_CLEAN.md",
]


def _sha256_lf(path: Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def test_entry_contract_lf_hashes_match_disk():
    contract = yaml.safe_load((ROOT / "ENTRY_CONTRACT.yaml").read_text(encoding="utf-8"))
    hashes = contract["canonical_lf_sha256"]
    assert len(hashes) >= 6
    for rel_path, expected_digest in hashes.items():
        fpath = ROOT / rel_path
        assert fpath.is_file(), f"Missing contract file: {rel_path}"
        assert _sha256_lf(fpath) == expected_digest, f"LF SHA-256 drift detected in {rel_path}"


def test_onboarding_docs_have_no_forbidden_stale_markers():
    contract = yaml.safe_load((ROOT / "ENTRY_CONTRACT.yaml").read_text(encoding="utf-8"))
    stale_markers = contract["forbidden_stale_markers"]
    for rel_doc in ONBOARDING_DOCS:
        fpath = ROOT / rel_doc
        assert fpath.is_file(), f"Missing onboarding doc: {rel_doc}"
        text = fpath.read_text(encoding="utf-8")
        for marker in stale_markers:
            assert marker not in text, f"Stale marker {marker!r} found in {rel_doc}"


def test_onboarding_docs_reference_single_entry_contract():
    for rel_doc in ONBOARDING_DOCS[:6]:
        text = (ROOT / rel_doc).read_text(encoding="utf-8")
        assert "ENTRY_CONTRACT.yaml" in text, f"{rel_doc} must reference ENTRY_CONTRACT.yaml"


@pytest.mark.slow
def test_tier0_commands_pass_with_exit_code_zero():
    for cmd in (
        [sys.executable, "hello_polydim.py"],
        [sys.executable, "-m", "einsof_mvm_lab.everyday_mvms", "--self-test"],
        [sys.executable, "audit_zero_trust_ast.py"],
    ):
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, f"{cmd} failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip(), f"{cmd} produced empty stdout"


def test_safe_zip_valid_extraction_and_sha256_verification(tmp_path: Path):
    zpath = tmp_path / "good.zip"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("polydim/hello.txt", "stiefel-ok\n")
    digest = hashlib.sha256(zpath.read_bytes()).hexdigest()

    dest = tmp_path / "out"
    res = safe_extract_zip(zpath, dest, expected_sha256=digest)
    assert res["status"] == "OK"
    assert res["extracted_files"] == 1
    assert (dest / "polydim" / "hello.txt").read_text(encoding="utf-8") == "stiefel-ok\n"

    with pytest.raises(UnsafeArchiveError, match="SHA-256 mismatch"):
        safe_extract_zip(zpath, tmp_path / "bad_hash", expected_sha256="0" * 64)


@pytest.mark.parametrize(
    "bad_name",
    [
        "../evil.py",
        r"..\..\evil.py",
        r"sub\..\evil.py",
        "/etc/passwd",
        r"\Windows\System32\evil.dll",
        "C:/Windows/win.ini",
        r"\\attacker\share\payload.exe",
        "benign.txt:hidden_ads",
    ],
)
def test_safe_zip_rejects_traversal_backslash_unc_and_ads(tmp_path: Path, bad_name: str):
    zpath = tmp_path / "attack.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        info = zipfile.ZipInfo(bad_name)
        zf.writestr(info, b"pwn")
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(zpath, tmp_path / "out")


def test_safe_zip_rejects_posix_symlink_and_windows_reparse_point(tmp_path: Path):
    z_sym = tmp_path / "sym.zip"
    with zipfile.ZipFile(z_sym, "w") as zf:
        info = zipfile.ZipInfo("link_out")
        info.create_system = 3  # UNIX
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, b"/etc/passwd")
    with pytest.raises(UnsafeArchiveError, match="Symlink"):
        safe_extract_zip(z_sym, tmp_path / "out_sym")

    z_rep = tmp_path / "reparse.zip"
    with zipfile.ZipFile(z_rep, "w") as zf:
        info = zipfile.ZipInfo("junction_dir/")
        info.create_system = 0  # FAT/NTFS/DOS
        info.external_attr = 0x0410  # DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT
        zf.writestr(info, b"")
    with pytest.raises(UnsafeArchiveError, match="reparse"):
        safe_extract_zip(z_rep, tmp_path / "out_rep")


def test_safe_zip_rejects_zip_bomb_limit(tmp_path: Path):
    zpath = tmp_path / "bomb.zip"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.bin", b"A" * 4096)
    with pytest.raises(UnsafeArchiveError, match="exceeds cap|limit"):
        safe_extract_zip(zpath, tmp_path / "out_bomb", max_total_bytes=1024)


def test_drive_work_mirrors_clean_when_mounted():
    work_root = Path(r"G:\Mi unidad\work")
    if not work_root.exists():
        pytest.skip("Google Drive G:\\Mi unidad\\work not mounted")
    contract = yaml.safe_load((ROOT / "ENTRY_CONTRACT.yaml").read_text(encoding="utf-8"))
    stale_markers = contract["forbidden_stale_markers"]
    for name in ("LEAME_PRIMERO_ACCESO_PROYECTO.txt", "README_OVERVIEW.md"):
        p = work_root / name
        assert p.is_file(), f"Missing Drive file: {p}"
        txt = p.read_text(encoding="utf-8")
        for marker in stale_markers:
            assert marker not in txt, f"Stale marker {marker!r} found in {p}"
