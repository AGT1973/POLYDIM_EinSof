"""P0 Red-Team security & regression tests for TALOS-TAP (H-01, H-02, H-03, H-04, H-06, H-20, H-21, E-01, T-01)."""
from __future__ import annotations

import ast
import io
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from talos_tap import _security, talos_tap_mcp
from talos_tap.einsof2_vector_adapter import load_source_chunks
from talos_tap.gemini_interactions_cache_bridge import DEFAULT_PREFIX_PATH, load_canonical_prefix
from talos_tap.talos_isa_codec import PREFIX_PATH as ISA_V1_PREFIX_PATH, load_isa_prefix
from talos_tap.talos_isa_v2_gate import (
    PREFIX_V2_PATH,
    EvidenceLedger,
    verify_isa_output,
)


class _FakeHeaders(dict):
    def get(self, key, default=None):
        for k, v in self.items():
            if k.lower() == key.lower():
                return v
        return default


class _FakeHTTPResponse:
    def __init__(self, chunks: list[bytes], headers: dict[str, str] | None = None):
        self._stream = io.BytesIO(b"".join(chunks))
        self.headers = _FakeHeaders(headers or {})

    def read(self, amt: int = -1) -> bytes:
        return self._stream.read(amt)


# --- H-01: Client cannot inject evidence_ledger or disable strict_isa ---
def test_h01_schema_strips_ledger_and_strict_isa() -> None:
    tool = next(t for t in talos_tap_mcp.TOOLS_SCHEMA if t["name"] == "talos_gemini_cached_ask")
    props = tool["inputSchema"]["properties"]
    assert "evidence_ledger" not in props
    assert "strict_isa" not in props


def test_h01_rejects_strict_isa_false_and_client_ledger() -> None:
    with pytest.raises(ValueError, match="strict_isa"):
        talos_tap_mcp.tool_talos_gemini_cached_ask({"prompt": "hi", "strict_isa": False})
    with pytest.raises(ValueError, match="evidence_ledger"):
        talos_tap_mcp.tool_talos_gemini_cached_ask(
            {"prompt": "hi", "evidence_ledger": {"kv_receipts": []}}
        )


def test_h01_serverside_ledger_quarantines_unanchored_kv() -> None:
    fake_reply = "KV|GEM|1000|900|50|90.00|85.50"

    class _FakeSession:
        key_source = "env"
        prefix_sha256 = "a" * 64

        def ask(self, prompt, model_override=None, extra_context=None):
            from types import SimpleNamespace

            m = SimpleNamespace(
                turn=1,
                model="fake-model",
                interaction_id="i1",
                previous_interaction_id=None,
                latency_ms=10.0,
                total_input_tokens=10,
                total_cached_tokens=0,
                uncached_input_tokens=10,
                total_output_tokens=5,
                cache_hit_ratio=0.0,
                effective_input_cost_ratio=1.0,
                input_cost_savings_pct=0.0,
            )
            return fake_reply, m

    talos_tap_mcp._GEMINI_SESSIONS.clear()
    talos_tap_mcp._GEMINI_LEDGERS.clear()
    talos_tap_mcp._GEMINI_SESSIONS[("s_h01", "talos_isa_v2", "fake-model")] = _FakeSession()  # type: ignore[assignment]
    res = talos_tap_mcp.tool_talos_gemini_cached_ask(
        {
            "prompt": "status",
            "session_id": "s_h01",
            "model": "fake-model",
            "prefix_mode": "talos_isa_v2",
        }
    )
    assert res["isa_gate"]["ok"] is False
    assert res["isa_gate"]["raw_reply_quarantined"] is True
    assert fake_reply not in res["reply"]


# --- H-02: Path traversal / symlink / exfiltration containment ---
def test_h02_rejects_traversal_and_outside_root(tmp_path: Path) -> None:
    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("CANARY_SECRET_12345", encoding="utf-8")

    with pytest.raises(ValueError, match="escapes allowed roots"):
        _security.validate_source_path(str(outside_file), allowed_roots=[SUITE_ROOT])

    with pytest.raises(ValueError, match="escapes allowed roots"):
        load_source_chunks(str(outside_file), allowed_roots=[SUITE_ROOT])

    with pytest.raises(ValueError, match="escapes allowed roots"):
        talos_tap_mcp.tool_talos_einsof2_vector_roundtrip(
            {"query": "test", "source_path": str(outside_file)}
        )

    with pytest.raises(ValueError, match="escapes allowed roots"):
        _security.validate_source_path("../../../../etc/passwd", allowed_roots=[SUITE_ROOT])

    with pytest.raises(ValueError, match="null byte"):
        _security.validate_source_path("README.md\x00.txt", allowed_roots=[SUITE_ROOT])


def test_h02_rejects_symlink_source(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("CANARY_SYMLINK", encoding="utf-8")
    link = allowed / "link.txt"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires elevated privilege on this host")

    with pytest.raises(ValueError, match="[Ss]ymlink"):
        _security.validate_source_path(str(link), allowed_roots=[allowed])


def test_h02_allows_regular_file_inside_root(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    f = allowed / "doc.txt"
    f.write_text("hello world stiefel", encoding="utf-8")
    chunks, sha, nbytes = load_source_chunks(str(f), allowed_roots=[allowed])
    assert chunks == ["hello world stiefel"]
    assert len(sha) == 64 and nbytes == len(b"hello world stiefel")


# --- H-03: Strict URL allowlist, no file://, no userinfo, no redirects ---
@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://192.168.100.21:11434",
        "http://user:pass@192.168.100.21:11434",
        "http://evil.example.com:11434",
        "http://169.254.169.254:80",
        "http://192.168.100.21:11434/api/chat",
        "http://192.168.100.21:11434?x=1",
        "http://192.168.100.21:11434#frag",
        "http://192.168.100.21:8080",
    ],
)
def test_h03_rejects_disallowed_ollama_urls(bad_url: str) -> None:
    with pytest.raises(ValueError):
        _security.validate_ollama_url(bad_url)
    with pytest.raises(ValueError):
        talos_tap_mcp.tool_talos_persona_chat({"prompt": "hi", "ollama_url": bad_url})
    with pytest.raises(ValueError):
        talos_tap_mcp.tool_talos_einsof2_vector_roundtrip({"query": "hi", "ollama_url": bad_url})


def test_h03_allows_valid_ollama_url() -> None:
    assert _security.validate_ollama_url("http://192.168.100.21:11434/") == "http://192.168.100.21:11434"
    assert _security.validate_ollama_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434"


def test_h03_no_redirect_handler_blocks_302() -> None:
    handler = _security.NoRedirectHandler()
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat")
    with pytest.raises(ValueError, match="redirect blocked"):
        handler.redirect_request(req, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/")


# --- H-04: Prefix files & MANIFEST integrity ---
def test_h04_prefix_files_exist_and_load() -> None:
    assert ISA_V1_PREFIX_PATH.is_file()
    assert PREFIX_V2_PATH.is_file()
    assert DEFAULT_PREFIX_PATH.is_file()
    txt1, sha1, b1 = load_isa_prefix()
    txt_c, sha_c, b_c = load_canonical_prefix()
    assert b1 > 4096 and len(sha1) == 64 and len(txt1) > 4096
    assert b_c > 4096 and len(sha_c) == 64 and len(txt_c) > 4096


def test_h04_manifest_covers_talos_tap_and_hashes_match() -> None:
    import hashlib

    manifest = json.loads((SUITE_ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    required = [
        "talos_tap/talos_isa_prefix.md",
        "talos_tap/talos_isa_v2_prefix.md",
        "talos_tap/persona_mathesis_canonical_prefix.md",
        "talos_tap/talos_isa_codec.py",
        "talos_tap/TALOS_SPEC_v1.md",
        "talos_tap/einsof2_vector_adapter.py",
        "talos_tap/vector_ensemble_router.py",
        "talos_tap/_security.py",
        "talos_tap/test_talos_tap.py",
        "talos_tap/test_talos_tap_mcp.py",
        "pytest.ini",
    ]
    for rel in required:
        assert rel in files, f"Missing in MANIFEST.json: {rel}"
        p = SUITE_ROOT / rel
        assert p.is_file(), f"Missing file on disk: {rel}"
        norm = p.read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(norm).hexdigest() == files[rel]["sha256_lf"], f"SHA mismatch: {rel}"


# --- H-06: Bounded HTTP cumulative read & error read ---
def test_h06_bounded_read_rejects_oversized_content_length_and_stream() -> None:
    big_cl = _FakeHTTPResponse([b"{}"], headers={"Content-Length": str(_security.MAX_HTTP_RESPONSE_BYTES + 1)})
    with pytest.raises(ValueError, match="Content-Length"):
        _security.read_bounded_bytes(big_cl)

    chunk = b"x" * 65536
    stream = _FakeHTTPResponse([chunk] * 40)  # 2.5 MiB without Content-Length
    with pytest.raises(ValueError, match="exceeded limit"):
        _security.read_bounded_bytes(stream)

    err = urllib.error.HTTPError(
        "http://127.0.0.1:11434/api/chat",
        500,
        "err",
        _FakeHeaders(),
        io.BytesIO(b"A" * (_security.MAX_HTTP_ERROR_BYTES + 500)),
    )
    msg = _security.read_bounded_error(err)
    assert "exceeded" in msg


# --- H-20: Non-colliding tuple session keys ---
def test_h20_tuple_cache_keys_do_not_collide() -> None:
    class _StubSession:
        def __init__(self, model, prefix_path=None):
            self.model = model
            self.prefix_path = prefix_path
            self.key_source = "stub"
            self.prefix_sha256 = "0" * 64

        def ask(self, prompt, model_override=None, extra_context=None):
            from types import SimpleNamespace

            return "OK", SimpleNamespace(
                turn=1,
                model=model_override or self.model,
                interaction_id="i",
                previous_interaction_id=None,
                latency_ms=1.0,
                total_input_tokens=1,
                total_cached_tokens=0,
                uncached_input_tokens=1,
                total_output_tokens=1,
                cache_hit_ratio=0.0,
                effective_input_cost_ratio=1.0,
                input_cost_savings_pct=0.0,
            )

    talos_tap_mcp._GEMINI_SESSIONS.clear()
    talos_tap_mcp._GEMINI_LEDGERS.clear()
    with patch.object(talos_tap_mcp, "GeminiInteractionsCacheSession", _StubSession):
        talos_tap_mcp.tool_talos_gemini_cached_ask({"prompt": "p", "session_id": "a::talos_isa_v1", "prefix_mode": "default", "model": "m1"})
        talos_tap_mcp.tool_talos_gemini_cached_ask({"prompt": "p", "session_id": "a", "prefix_mode": "talos_isa_v1", "model": "m1"})
        talos_tap_mcp.tool_talos_gemini_cached_ask({"prompt": "p", "session_id": "a", "prefix_mode": "talos_isa_v1", "model": "m2"})
    assert len(talos_tap_mcp._GEMINI_SESSIONS) == 3
    assert ("a::talos_isa_v1", "default", "m1") in talos_tap_mcp._GEMINI_SESSIONS
    assert ("a", "talos_isa_v1", "m1") in talos_tap_mcp._GEMINI_SESSIONS
    assert ("a", "talos_isa_v1", "m2") in talos_tap_mcp._GEMINI_SESSIONS


# --- H-21: Expanded secret leak regex patterns ---
@pytest.mark.parametrize(
    "token",
    [
        "github_" + "pat_" + "11ABCDEFG0123456789_abcdefghijklmnop",
        "AK" + "IA" + "IOSFODNN7EXAMPLE",
        "h" + "f_" + "abcdefghijklmnopqrstuvwxyz123456",
        "xox" + "b-" + "1234567890-1234567890-abcdef",
        "glp" + "at-" + "abcdefghijklmnopqrstuvwx",
        "ppl" + "x-" + "abcdefghijklmnopqrstuvwxyz",
        "gs" + "k_" + "abcdefghijklmnopqrstuvwxyz",
        "sk-" + "proj-" + "abcdefghijklmnopqrstuvwxyz1234",
    ],
)
def test_h21_blocks_expanded_secret_patterns(token: str) -> None:
    line = f"TASK|inspect|{token}|ISA"
    rep = verify_isa_output(line, EvidenceLedger(), strict_mode=True)
    assert rep.ok is False
    assert any(b.code == "SECRET_LEAK_BLOCKED" for b in rep.blocked_lines)
    assert token not in rep.safe_reply


# --- E-01: Zero `except Exception: pass` across patched files ---
@pytest.mark.parametrize(
    "rel_path",
    [
        "setup_einsof.py",
        "mcp_servers/polydim_einsof_mcp.py",
        "talos_tap/vector_ensemble_router.py",
        "talos_tap/talos_tap_mcp.py",
        "talos_tap/_security.py",
        "talos_tap/gemini_interactions_cache_bridge.py",
        "talos_tap/einsof2_vector_adapter.py",
    ],
)
def test_e01_zero_broad_except_pass(rel_path: str) -> None:
    src = (SUITE_ROOT / rel_path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            is_broad = node.type is None or (
                isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
            )
            is_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
            if is_broad and is_pass:
                hits.append(node.lineno)
    assert hits == [], f"Found except Exception: pass in {rel_path} at lines {hits}"


# --- T-01: Existing standalone TALOS test scripts executed via pytest ---
@pytest.mark.parametrize(
    "script",
    [
        "talos_tap/test_talos_tap.py",
        "talos_tap/test_talos_tap_mcp.py",
    ],
)
@pytest.mark.slow
def test_t01_talos_tap_standalone_scripts_pass(script: str) -> None:
    proc = subprocess.run(
        [sys.executable, str(SUITE_ROOT / script)],
        cwd=str(SUITE_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"{script} failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
