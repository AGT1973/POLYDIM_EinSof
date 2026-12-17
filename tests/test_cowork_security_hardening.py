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
    assert "--api-key" in skill_md
    assert "OLLAMA_HOST=0.0.0.0" not in skill_md
    assert "serve --host 0.0.0.0" not in skill_md
