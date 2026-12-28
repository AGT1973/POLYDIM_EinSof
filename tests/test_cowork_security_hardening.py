#!/usr/bin/env python3
"""Regression tests for the 2026-12-16 security hardening fixes (commit > 1394b02)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import setup_einsof
from standard_harness import polydim_standard_cli


def test_setup_einsof_no_hardcoded_private_aladin_ip():
    assert setup_einsof.DEFAULT_ALADIN_IP == "" or "192.168.100.21" not in setup_einsof.DEFAULT_ALADIN_IP


def test_setup_einsof_mcp_write_requires_confirmation_or_yes(tmp_path: Path, monkeypatch):
    fake_home = tmp_path / "home"
    cfg_dir = fake_home / ".gemini" / "config"
    cfg_dir.mkdir(parents=True)
    cfg_path = cfg_dir / "mcp_config.json"
    sentinel = json.dumps({"mcpServers": {"existing": {"command": "keep-me"}}}, indent=2)
    cfg_path.write_text(sentinel, encoding="utf-8")

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    # Non-interactive without --yes must NOT overwrite existing mcp_config.json
    class _FakeStdin:
        def isatty(self):
            return False

    monkeypatch.setattr(sys, "stdin", _FakeStdin())
    setup_einsof.configure_antigravity_mcp("http://127.0.0.1:11434", "einsof2-analytical-stiefel", assume_yes=False)
    assert cfg_path.read_text(encoding="utf-8") == sentinel

    # With assume_yes=True, writes backup + updates MCP config
    setup_einsof.configure_antigravity_mcp("http://127.0.0.1:11434", "einsof2-analytical-stiefel", assume_yes=True)
    updated = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "polydim_einsof" in updated["mcpServers"]
    assert "existing" in updated["mcpServers"]
    assert (cfg_dir / "mcp_config.json.bak").exists()


@pytest.mark.slow
def test_setup_einsof_atelier_background_logs_and_prints_pid(tmp_path: Path, monkeypatch, capsys):
    # Create temporary SUITE_DIR with dummy aiide_server.py that exits quickly
    fake_suite = tmp_path / "suite"
    fake_suite.mkdir()
    dummy_srv = fake_suite / "aiide_server.py"
    dummy_srv.write_text("import sys; print('atelier-boot', flush=True)\n", encoding="utf-8")
    monkeypatch.setattr(setup_einsof, "SUITE_DIR", fake_suite)

    class _FakeStdin:
        def isatty(self):
            return False

    monkeypatch.setattr(sys, "stdin", _FakeStdin())
    skipped = setup_einsof.verify_mathesis_and_atelier(start_atelier=True, port=59876, assume_yes=False)
    assert skipped.startswith("SKIPPED_BY_USER")

    status = setup_einsof.verify_mathesis_and_atelier(start_atelier=True, port=59876, assume_yes=True)
    out = capsys.readouterr().out
    assert "PID=" in out
    assert "Stop-Process -Id" in out or "kill " in out
    assert (fake_suite / "logs" / "aiide_server.log").exists()
    assert "PID=" in status


def test_setup_einsof_confirm_command_requires_consent(monkeypatch):
    class _FakeStdin:
        def isatty(self):
            return False

    monkeypatch.setattr(sys, "stdin", _FakeStdin())
    assert setup_einsof._confirm_command("pip install numpy", assume_yes=False) is False
    assert setup_einsof._confirm_command("pip install numpy", assume_yes=True) is True


def test_polydim_standard_cli_rejects_unauthenticated_non_loopback():
    rc = polydim_standard_cli.main(["serve", "--host", "0.0.0.0", "--port", "11435"])
    assert rc == 2


def test_cowork_install_skill_hardened():
    skill_md = (ROOT / ".agents" / "skills" / "polydim-cowork-install" / "SKILL.md").read_text(encoding="utf-8")
    assert "127.0.0.1:11434" in skill_md
    assert "--host 127.0.0.1 --port 11435" in skill_md
    assert "SHA256SUMS" in skill_md
    assert "ssh-keygen -Y verify" in skill_md
    assert "allowed_signers" in skill_md
    assert "--allow-unauthenticated-lan" not in skill_md
    assert "--api-key" in skill_md
    assert "OLLAMA_HOST=0.0.0.0" not in skill_md
    assert "serve --host 0.0.0.0" not in skill_md
    assert (ROOT / "allowed_signers").is_file()


def test_no_allow_unauthenticated_lan_flag_anywhere():
    for rel in ("polydim/miniserver.py", "standard_harness/polydim_standard_cli.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "--allow-unauthenticated-lan" not in src, f"Unauth LAN bypass still present in {rel}"


@pytest.mark.slow
def test_no_hardcoded_pg_passwords_repo_wide():
    import re
    pat = re.compile(
        r'PGPASSWORD["\']?\s*,\s*["\'][^"\']+["\']'
        r'|Polydim#2027!'
        r'|\bpassword\s*=\s*["\'][^"\']+["\']'
        r'|\bPG_?PASSWORD\s*=\s*["\'][^"\']+["\']'
        r'|for\s+\w+\s+in\s+\[\s*["\'](?:1234|123|postgres)["\']',
        re.I,
    )
    offenders = []
    for p in ROOT.rglob("*.py"):
        rel = str(p.relative_to(ROOT)).replace("\\", "/")
        if any(seg in rel.split("/") for seg in (".git", "__pycache__", "_HISTORICO", "node_modules", ".venv")):
            continue
        if rel == "tests/test_cowork_security_hardening.py":
            continue
        for i, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if pat.search(ln):
                offenders.append(f"{rel}:{i}: {ln.strip()}")
    assert not offenders, "Hardcoded PG password fallbacks found:\n" + "\n".join(offenders)


def test_ibm_manifest_matches_lf_git_bytes():
    import hashlib
    arch = ROOT / "quantum" / "data" / "ibm_immutable_archive"
    manifest = json.loads((arch / "MANIFEST_SHA256.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    assert len(files) == manifest["file_count"]
    mismatches = []
    for entry in files:
        fp = arch / entry["relative_path"]
        lf_bytes = fp.read_bytes().replace(b"\r\n", b"\n")
        actual_sha = hashlib.sha256(lf_bytes).hexdigest()
        if actual_sha != entry["sha256"]:
            mismatches.append((entry["relative_path"], entry["sha256"], actual_sha))
        if len(lf_bytes) != entry["bytes"]:
            mismatches.append((f"{entry['relative_path']}:bytes", entry["bytes"], len(lf_bytes)))
    assert not mismatches, f"MANIFEST_SHA256.json LF mismatches: {mismatches[:5]}"


def test_setup_einsof_interactive_db_does_not_swallow_stdin():
    src = (ROOT / "setup_einsof.py").read_text(encoding="utf-8")
    assert "capture_output=assume_yes" in src


def test_setup_einsof_defaults_and_pgvector_no_hardcoded_password(monkeypatch):
    import inspect
    from tools import setup_pgvector_graphrag

    sig = inspect.signature(setup_einsof.verify_mathesis_and_atelier)
    assert sig.parameters["assume_yes"].default is False

    monkeypatch.delenv("PGPASSWORD", raising=False)
    pg_src = (ROOT / "tools" / "setup_pgvector_graphrag.py").read_text(encoding="utf-8")
    assert '"123"' not in pg_src
    assert 'os.environ.get("PGPASSWORD", "")' in pg_src
    assert setup_pgvector_graphrag._confirm_step("pip install psycopg2-binary", assume_yes=False) is False


def test_gemini_keys_use_header_and_sabios_defaults_free_only():
    import inspect
    from scripts import sabios_dispatcher

    sig = inspect.signature(sabios_dispatcher.run_sabios_fanout)
    assert sig.parameters["allow_paid"].default is False

    for rel in ("scripts/sabios_dispatcher.py", "mcp_servers/polydim_einsof_mcp.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "?key={" not in src
        assert "x-goog-api-key" in src


def test_gateway_direct_rejects_unauthenticated_non_loopback():
    from standard_harness import universal_harness_gateway as ug
    assert ug.main(["--host", "0.0.0.0"]) == 2
    assert ug._is_loopback_host("127.0.0.1") and ug._is_loopback_host("::1") and ug._is_loopback_host("localhost")
    assert not ug._is_loopback_host("0.0.0.0") and not ug._is_loopback_host("192.168.100.21")


def test_gateway_uses_constant_time_key_compare():
    src = (ROOT / "standard_harness/universal_harness_gateway.py").read_text(encoding="utf-8")
    assert "hmac.compare_digest" in src
    assert 'auth == f"Bearer {gw.config.api_key}"' not in src
