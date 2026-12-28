#!/usr/bin/env python3
"""P1/Opción-C adversarial hardening & CI discovery tests for talos_tap and MCP.

Covers remaining Deep Council / Red-Team items (2026-12-26):
- H-05: Fail-closed JSON-RPC 2.0 validation on non-dict roots, bool id, non-dict params/arguments.
- T-01: Subprocess CI execution of standalone talos_tap/test_talos_tap*.py suites.
- Top Risk #3: Secret redaction & truncation on MCP error replies and HTTP error bodies.
- Perplexity #1/#2/#3/#4: Cumulative HTTP cap without Content-Length, redirect blocker,
  userinfo/link-local rejection, API path traversal, source path null-byte/symlink guards,
  and server-side ledger preservation across cache hits.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path
from typing import Any, Dict, List

import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from talos_tap import _security, talos_tap_mcp


def _capture_handle(req: Any) -> List[Dict[str, Any]]:
    buf = io.StringIO()
    orig_stdout = sys.stdout
    try:
        sys.stdout = buf
        talos_tap_mcp.handle_request(req)
    finally:
        sys.stdout = orig_stdout
    out: List[Dict[str, Any]] = []
    for ln in buf.getvalue().splitlines():
        if ln.strip():
            out.append(json.loads(ln))
    return out


# --- H-05: JSON-RPC 2.0 root/params/arguments fuzzing ---
@pytest.mark.parametrize("bad_root", [[], [1, 2], "hello", 123, 3.14, True, False, None])
def test_h05_non_dict_json_root_returns_invalid_request(bad_root: Any) -> None:
    replies = _capture_handle(bad_root)
    assert len(replies) == 1
    assert replies[0]["error"]["code"] == -32600


@pytest.mark.parametrize("bad_id", [True, False, [], {}, 1.5])
def test_h05_invalid_request_id_rejected(bad_id: Any) -> None:
    replies = _capture_handle({"jsonrpc": "2.0", "id": bad_id, "method": "ping"})
    assert len(replies) == 1
    assert replies[0]["error"]["code"] == -32600


@pytest.mark.parametrize("bad_method", [None, "", 42, [], {}])
def test_h05_invalid_method_rejected(bad_method: Any) -> None:
    replies = _capture_handle({"jsonrpc": "2.0", "id": 1, "method": bad_method})
    assert len(replies) == 1
    assert replies[0]["error"]["code"] == -32600


@pytest.mark.parametrize("bad_params", [[1], "bad", 42, True])
def test_h05_non_dict_params_returns_invalid_params(bad_params: Any) -> None:
    replies = _capture_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": bad_params})
    assert len(replies) == 1
    assert replies[0]["error"]["code"] == -32602


@pytest.mark.parametrize("bad_args", [[1], "bad", 99, False])
def test_h05_non_dict_arguments_returns_invalid_params(bad_args: Any) -> None:
    replies = _capture_handle(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "talos_list_slabs", "arguments": bad_args},
        }
    )
    assert len(replies) == 1
    assert replies[0]["error"]["code"] == -32602


@pytest.mark.slow
def test_h05_stdio_subprocess_survives_malformed_batch() -> None:
    payload = "\n".join(
        [
            "not-json",
            "[]",
            "123",
            '"str"',
            "null",
            '{"jsonrpc":"2.0","id":true,"method":"ping"}',
            '{"jsonrpc":"2.0","id":10,"method":"tools/call","params":["bad"]}',
            '{"jsonrpc":"2.0","id":11,"method":"ping"}',
        ]
    ) + "\n"
    proc = subprocess.run(
        [sys.executable, str(SUITE_ROOT / "talos_tap" / "talos_tap_mcp.py")],
        input=payload,
        text=True,
        capture_output=True,
        cwd=str(SUITE_ROOT),
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 8
    assert lines[0]["error"]["code"] == -32700
    assert lines[1]["error"]["code"] == -32600
    assert lines[6]["error"]["code"] == -32602
    assert lines[7]["id"] == 11 and lines[7]["result"] == {}


# --- Top Risk #3: Secret redaction & error truncation ---
@pytest.mark.parametrize(
    "canary",
    [
        "AI" + "zaSy" + "DUMMYTOKEN0123456789abcdefgh",
        "sk-" + "or-v1-" + "0123456789abcdef0123456789ab",
        "sk-" + "proj-" + "0123456789abcdef0123456789",
        "gh" + "p_" + "0123456789abcdef0123456789",
        "github_" + "pat_" + "11ABCDEFG0123456789_abcdefghijklmnop",
        "AK" + "IA" + "IOSFODNN7EXAMPLE",
        "h" + "f_" + "abcdefghijklmnopqrstuvwxyz123456",
        "xox" + "b-" + "1234567890-1234567890-abcdef",
        "glp" + "at-" + "abcdefghijklmnopqrstuvwx",
        "ppl" + "x-" + "abcdefghijklmnopqrstuvwxyz",
        "gs" + "k_" + "abcdefghijklmnopqrstuvwxyz",
        "cs" + "k-" + "abcdefghijklmnopqrstuvwxyz",
        "GOC" + "SPX-" + "abcdefghijklmnopqrstuv",
        "A" + "Q." + "abcdefghijklmnopqrstuvwx",
        "KGA" + "T_" + "abcdefghijklmnopqrstuvwxyz",
        "0123456789abcdef0123456789abcdef" + "." + "AbCdEfGhIjKlMnOp",
        "Bear" + "er " + "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "-----BEGIN " + "PRIVATE KEY-----\nMIIEvAIBADANBg\n-----END " + "PRIVATE KEY-----",
    ],
)
def test_redact_secrets_strips_all_token_families(canary: str) -> None:
    cleaned = _security.redact_secrets(f"leak={canary} end")
    assert canary not in cleaned
    assert "[REDACTED_SECRET]" in cleaned


def test_mcp_error_reply_redacts_secret_and_truncates(monkeypatch: pytest.MonkeyPatch) -> None:
    canary = "sk-" + "proj-" + "SECRETVALUE1234567890abcdef"

    def _boom(_args: Dict[str, Any]) -> Dict[str, Any]:
        raise RuntimeError(f"failed with {canary} " + ("X" * 1200))

    monkeypatch.setitem(talos_tap_mcp._DISPATCH, "talos_list_slabs", _boom)
    replies = _capture_handle(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "talos_list_slabs", "arguments": {}},
        }
    )
    assert len(replies) == 1
    res = replies[0]["result"]
    assert res["isError"] is True
    payload = json.loads(res["content"][0]["text"])
    assert payload["ok"] is False
    assert canary not in payload["error"]
    assert "[REDACTED_SECRET]" in payload["error"]
    assert payload["error"].endswith("...[truncated]")


# --- Perplexity #2/#3/#4: Transport & path edge cases ---
class _FakeResp:
    def __init__(self, chunks: List[bytes], headers: Dict[str, str] | None = None) -> None:
        self._chunks = list(chunks)
        self.headers = headers or {}

    def read(self, _n: int = -1) -> bytes:
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


def test_read_bounded_bytes_rejects_oversized_content_length() -> None:
    resp = _FakeResp([b"{}"], headers={"Content-Length": "9999999"})
    with pytest.raises(ValueError, match="Content-Length"):
        _security.read_bounded_bytes(resp, max_bytes=1024)


def test_read_bounded_bytes_rejects_cumulative_chunked_overflow() -> None:
    resp = _FakeResp([b"a" * 600, b"b" * 600], headers={})
    with pytest.raises(ValueError, match="exceeded limit"):
        _security.read_bounded_bytes(resp, max_bytes=1024)


def test_read_bounded_error_redacts_secrets() -> None:
    fp = io.BytesIO(("upstream err " + "h" + "f_" + "abcdefghijklmnopqrstuvwxyz123456").encode("utf-8"))
    err = urllib.error.HTTPError("http://127.0.0.1:11434/api/tags", 500, "ERR", {}, fp)
    msg = _security.read_bounded_error(err)
    assert ("h" + "f_") not in msg
    assert "[REDACTED_SECRET]" in msg


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "http://user:pass@127.0.0.1:11434",
        "http://169.254.169.254:11434",
        "http://0.0.0.0:11434",
        "http://127.0.0.1:11434/extra",
        "http://127.0.0.1:11434?x=1",
        "http://evil.example.com:11434",
    ],
)
def test_validate_ollama_url_rejects_hostile_origins(bad_url: str) -> None:
    with pytest.raises(ValueError):
        _security.validate_ollama_url(bad_url)


@pytest.mark.parametrize(
    "bad_path",
    [
        "/etc/passwd",
        "/api/../secret",
        "/api/tags?x=1",
        "/api/tags#frag",
        r"/api\tags",
    ],
)
def test_validate_ollama_api_path_rejects_traversal(bad_path: str) -> None:
    with pytest.raises(ValueError):
        _security.validate_ollama_api_path(bad_path)


def test_redirect_handler_blocks_bounce() -> None:
    handler = _security.NoRedirectHandler()
    with pytest.raises(ValueError, match="redirect blocked"):
        handler.redirect_request(None, None, 302, "Found", {}, "http://169.254.169.254/")


def test_validate_source_path_rejects_null_byte_and_traversal(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="null byte"):
        _security.validate_source_path("foo\x00.txt", allowed_roots=[tmp_path])
    outside = tmp_path.parent / "outside_canary.txt"
    with pytest.raises(ValueError, match="escapes allowed roots"):
        _security.validate_source_path(str(outside), allowed_roots=[tmp_path])


def test_validate_source_path_rejects_symlink_when_supported(tmp_path: Path) -> None:
    target = tmp_path / "real.txt"
    target.write_text("ok", encoding="utf-8")
    link = tmp_path / "link.txt"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("OS does not permit unprivileged symlinks in this environment")
    with pytest.raises(ValueError, match="Symlink"):
        _security.validate_source_path(str(link), allowed_roots=[tmp_path])


# --- Perplexity #1: Server-side ledger enforced across cache hits ---
def test_gemini_cached_ask_keeps_ledger_server_side_on_cache_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: List[str] = []

    from types import SimpleNamespace

    class _FakeSession:
        def __init__(self, model: str, prefix_path: Any = None) -> None:
            self.model = model
            self.prefix_path = prefix_path
            self.key_source = "mock"
            self.prefix_sha256 = "a" * 64

        def ask(self, prompt: str, model_override: Any = None, extra_context: Any = None):
            calls.append(prompt)
            is_hit = len(calls) > 1
            metrics = SimpleNamespace(
                turn=len(calls),
                model=self.model,
                interaction_id=f"int_{len(calls)}",
                previous_interaction_id=f"int_{len(calls)-1}" if is_hit else None,
                latency_ms=12.5,
                total_input_tokens=5000,
                total_cached_tokens=4096 if is_hit else 0,
                uncached_input_tokens=904 if is_hit else 5000,
                total_output_tokens=20,
                cache_hit_ratio=4096 / 5000 if is_hit else 0.0,
                effective_input_cost_ratio=0.22 if is_hit else 1.0,
                input_cost_savings_pct=78.0 if is_hit else 0.0,
            )
            return "ACK|ok|status=PASS", metrics

    monkeypatch.setattr(talos_tap_mcp, "GeminiInteractionsCacheSession", _FakeSession)
    talos_tap_mcp._GEMINI_SESSIONS.clear()
    talos_tap_mcp._GEMINI_LEDGERS.clear()

    r1 = talos_tap_mcp.tool_talos_gemini_cached_ask(
        {"session_id": "p1_hit", "prompt": "first", "prefix_mode": "talos_isa_v2"}
    )
    assert r1["ok"] is True
    key = ("p1_hit", "talos_isa_v2", talos_tap_mcp.DEFAULT_GEMINI_MODEL)
    assert key in talos_tap_mcp._GEMINI_LEDGERS
    ledger_ref = talos_tap_mcp._GEMINI_LEDGERS[key]

    r2 = talos_tap_mcp.tool_talos_gemini_cached_ask(
        {"session_id": "p1_hit", "prompt": "second", "prefix_mode": "talos_isa_v2"}
    )
    assert r2["ok"] is True
    assert talos_tap_mcp._GEMINI_LEDGERS[key] is ledger_ref

    with pytest.raises(ValueError, match="evidence_ledger"):
        talos_tap_mcp.tool_talos_gemini_cached_ask(
            {
                "session_id": "p1_hit",
                "prompt": "inject",
                "prefix_mode": "talos_isa_v2",
                "evidence_ledger": {"forged": True},
            }
        )
    with pytest.raises(ValueError, match="strict_isa"):
        talos_tap_mcp.tool_talos_gemini_cached_ask(
            {
                "session_id": "p1_hit",
                "prompt": "bypass",
                "prefix_mode": "talos_isa_v2",
                "strict_isa": False,
            }
        )
    talos_tap_mcp._GEMINI_SESSIONS.clear()
    talos_tap_mcp._GEMINI_LEDGERS.clear()


# --- T-01: Standalone talos_tap tests executed under pytest CI discovery ---
@pytest.mark.parametrize(
    ("script_rel", "expected_marker"),
    [
        ("talos_tap/test_talos_tap.py", "ALL_TALOS_TAP_CHECKS_PASSED EXIT_CODE=0"),
        ("talos_tap/test_talos_tap_mcp.py", "ALL_MCP_STDIO_CHECKS_PASSED EXIT_CODE=0"),
    ],
)
@pytest.mark.slow
def test_t01_standalone_talos_tap_suites_pass(script_rel: str, expected_marker: str) -> None:
    proc = subprocess.run(
        [sys.executable, str(SUITE_ROOT / script_rel)],
        cwd=str(SUITE_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"{script_rel} failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert expected_marker in proc.stdout
