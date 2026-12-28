#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Suite Adversarial en Silicio — POLYDIM Standard-Format (safetensors/GGUF) & 16+ Harnesses
=========================================================================================
Valida (Regla 1 y Regla 15):
  1. Horneado (bake) de pesos base + adaptador LoRA/Stiefel -> `safetensors` 100% estándar
     (`trust_remote_code=False`, defecto Stiefel FP64 <= 1e-15, energía preservada).
  2. Sabuesos hostiles contra `safetensors`: `auto_map`, arquitectura custom, NaN/Inf,
     archivo truncado, adaptador PEFT sin fusionar.
  3. Auditoría binaria real de `GGUF` v3 estándar + ataques hostiles (magic corrupto,
     arquitectura no soportada, falta de `tokenizer.chat_template`).
  4. Prueba en vivo del Gateway Universal (`UniversalHarnessGateway`) conectado al
     Ollama real local (`http://127.0.0.1:11434`) en TODOS los protocolos:
     - GET /health & GET /v1/models
     - POST /v1/chat/completions (OpenAI Chat: OpenCode, OpenClaw, Hermes, Droid, Pi,
       Oh My Pi, Cline, Copilot CLI, DeepSeek Harness, Qwen Code, Terminal)
     - POST /v1/responses (OpenAI Responses: Codex CLI)
     - POST /v1/messages JSON + SSE + traducción de tool_use/tool_result (Claude Code)
     - Ataques hostiles HTTP (JSON malformado -> 400, ruta inexistente -> 404, auth -> 401).
  5. Validación estructural de los 16 harnesses generados (JSON/TOML/YAML válidos, 0 secretos).
"""

from __future__ import annotations

import json
import struct
import sys
import threading
import tomllib
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest

_P = Path(__file__).resolve()
ROOT = _P.parents[1] if (_P.parents[1] / "standard_harness").exists() else _P.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from standard_harness.harness_config_generator import (
    SUPPORTED_HARNESSES,
    generate_all_harness_configs,
)
from standard_harness.standard_model_packager import (
    audit_gguf_standard,
    audit_safetensors_standard,
    bake_stiefel_safetensors,
    merge_peft_safetensors_dir,
    read_safetensors_dict,
    write_minimal_gguf_v3,
    write_standard_safetensors,
)
from standard_harness.universal_harness_gateway import (
    GatewayConfig,
    UniversalHarnessGateway,
    anthropic_to_openai_request,
    format_anthropic_sse,
    openai_to_anthropic_response,
)


def test_bake_stiefel_safetensors_standard_and_isometry(tmp_path: Path):
    rng = np.random.default_rng(2026)
    base_weights = {
        "model.layers.0.self_attn.q_proj.weight": rng.standard_normal((128, 64)),
        "model.layers.0.self_attn.v_proj.weight": rng.standard_normal((64, 128)),
        "model.norm.weight": np.ones((64,), dtype=np.float64),
    }
    lora_adapters = {
        "model.layers.0.self_attn.q_proj.weight": (
            rng.standard_normal((8, 64)) * 0.05,
            rng.standard_normal((128, 8)) * 0.05,
            16.0,
            8,
        ),
        "model.layers.0.self_attn.v_proj.weight": (
            rng.standard_normal((8, 128)) * 0.05,
            rng.standard_normal((64, 8)) * 0.05,
            16.0,
            8,
        ),
    }
    # Incluye auto_map hostil para confirmar que el packager lo elimina
    base_config = {
        "architectures": ["Qwen2ForCausalLM"],
        "model_type": "qwen2",
        "hidden_size": 64,
        "auto_map": {"AutoModelForCausalLM": "modeling_custom.CustomPolydimModel"},
    }

    cert = bake_stiefel_safetensors(
        base_weights=base_weights,
        lora_adapters=lora_adapters,
        out_dir=tmp_path / "polydim_qwen_std",
        base_config=base_config,
        apply_stiefel_retraction=True,
        storage_dtype="F32",
        tokenizer_config={"chat_template": "{% for m in messages %}{{ m.content }}{% endfor %}"},
    )
    assert cert["status"] == "CERTIFIED_STANDARD_SAFETENSORS"
    assert "auto_map" in cert["stripped_custom_keys"]
    assert cert["audit"]["standard_compliant"] is True
    assert cert["audit"]["trust_remote_code_required"] is False
    assert cert["audit"]["nan_inf_tensors"] == 0
    assert cert["max_stiefel_defect_fp64"] <= 1.0e-15
    for m in cert["stiefel_metrics"].values():
        assert m["stiefel_defect_inf_fp64"] <= 1.0e-15
        assert m["frobenius_energy_rel_drift"] <= 1.0e-12


def test_safetensors_adversarial_hostile_rejections(tmp_path: Path):
    # 1. Rechazo de auto_map / arquitectura custom
    bad_dir = tmp_path / "bad_custom_loader"
    bad_dir.mkdir()
    write_standard_safetensors({"w": np.eye(8, dtype=np.float32)}, bad_dir / "model.safetensors")
    (bad_dir / "config.json").write_text(
        json.dumps({"architectures": ["PolydimCustomNonStandardLM"], "auto_map": {"AutoModel": "x.py"}}),
        encoding="utf-8",
    )
    res_bad = audit_safetensors_standard(bad_dir)
    assert res_bad["standard_compliant"] is False
    assert any("auto_map" in v for v in res_bad["violations"])
    assert any("Arquitectura no estándar" in v for v in res_bad["violations"])

    # 2. Rechazo de NaN en bytes binarios reales de safetensors
    nan_file = tmp_path / "nan_poison.safetensors"
    arr_ok = np.ones((4, 4), dtype="<f4")
    write_standard_safetensors({"w": arr_ok}, nan_file)
    # Inyectar NaN IEEE-754 directamente en el último float32 del archivo
    raw = bytearray(nan_file.read_bytes())
    raw[-4:] = struct.pack("<f", float("nan"))
    nan_file.write_bytes(bytes(raw))
    res_nan = audit_safetensors_standard(nan_file)
    assert res_nan["standard_compliant"] is False
    assert res_nan["nan_inf_tensors"] == 1

    # 3. Rechazo de archivo truncado
    trunc = tmp_path / "trunc.safetensors"
    trunc.write_bytes(b"\x10\x00\x00")
    assert audit_safetensors_standard(trunc)["standard_compliant"] is False

    # 4. Rechazo de adaptador PEFT crudo sin fusionar (ejemplo real del repo Qlora si existe)
    qlora_adapter = ROOT / "Qlora" / "einsof2-gemma4-31b-stiefel-adapter"
    if qlora_adapter.exists():
        res_peft = audit_safetensors_standard(qlora_adapter)
        assert res_peft["standard_compliant"] is False
        assert any("PEFT" in v for v in res_peft["violations"])


def test_gguf_binary_standard_and_hostile_attacks(tmp_path: Path):
    # GGUF v3 estándar válido
    good_gguf = write_minimal_gguf_v3(
        tmp_path / "polydim_qwen3_std.gguf",
        architecture="qwen3",
        model_name="polydim-qwen3-stiefel",
    )
    res_ok = audit_gguf_standard(good_gguf)
    assert res_ok["standard_compliant"] is True
    assert res_ok["custom_loader_required"] is False
    assert res_ok["gguf_version"] == 3
    assert res_ok["architecture"] == "qwen3"
    assert res_ok["has_chat_template"] is True

    # Ataque 1: arquitectura propietaria custom
    bad_arch = write_minimal_gguf_v3(
        tmp_path / "bad_arch.gguf",
        architecture="polydim_proprietary_v99",
    )
    res_arch = audit_gguf_standard(bad_arch)
    assert res_arch["standard_compliant"] is False
    assert any("no está en el conjunto estándar" in v for v in res_arch["violations"])

    # Ataque 2: sin chat_template
    no_tpl = write_minimal_gguf_v3(
        tmp_path / "no_tpl.gguf",
        architecture="llama",
        chat_template="",
    )
    res_tpl = audit_gguf_standard(no_tpl, require_chat_template=True)
    assert res_tpl["standard_compliant"] is False
    assert any("chat_template" in v for v in res_tpl["violations"])

    # Ataque 3: magic corrupto
    corrupt = tmp_path / "corrupt.gguf"
    corrupt.write_bytes(b"NOPE" + b"\x00" * 64)
    assert audit_gguf_standard(corrupt)["standard_compliant"] is False


def test_anthropic_tool_translation_and_sse():
    anth_req = {
        "model": "claude-sonnet-4",
        "system": [{"type": "text", "text": "You are POLYDIM."}],
        "max_tokens": 128,
        "tools": [
            {
                "name": "verify_stiefel",
                "description": "Check Stiefel defect",
                "input_schema": {"type": "object", "properties": {"dim": {"type": "integer"}}, "required": ["dim"]},
            }
        ],
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "Run check"}]},
            {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": "toolu_01", "name": "verify_stiefel", "input": {"dim": 4096}}],
            },
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "toolu_01", "content": "defect=1.1e-16"}],
            },
        ],
    }
    oai = anthropic_to_openai_request(anth_req, "einsof-qwen-comm-slm:latest")
    assert oai["model"] == "einsof-qwen-comm-slm:latest"
    assert oai["messages"][0]["role"] == "system"
    assert oai["messages"][2]["tool_calls"][0]["function"]["name"] == "verify_stiefel"
    assert oai["messages"][3]["role"] == "tool"
    assert oai["tools"][0]["function"]["name"] == "verify_stiefel"

    oai_resp = {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": "Checking manifold.",
                    "tool_calls": [
                        {"id": "call_99", "type": "function", "function": {"name": "verify_stiefel", "arguments": '{"dim": 4096}'}}
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 7},
    }
    anth_resp = openai_to_anthropic_response(oai_resp, "claude-sonnet-4")
    assert anth_resp["stop_reason"] == "tool_use"
    assert anth_resp["content"][0]["type"] == "text"
    assert anth_resp["content"][1]["type"] == "tool_use"
    assert anth_resp["content"][1]["input"] == {"dim": 4096}
    sse = format_anthropic_sse(anth_resp).decode("utf-8")
    assert "event: message_start" in sse
    assert "event: content_block_delta" in sse
    assert "event: message_stop" in sse


@pytest.mark.slow
def test_live_silicon_gateway_all_protocols_against_real_ollama():
    """
    Prueba real en silicio (0 mocks) levantando UniversalHarnessGateway en puerto efímero
    contra el servidor Ollama estándar local (127.0.0.1:11434) y validando:
      - GET /health
      - GET /v1/models
      - POST /v1/chat/completions (OpenAI Chat: OpenCode/OpenClaw/Hermes/Droid/Pi/Cline/Qwen/DeepSeek/Copilot)
      - POST /v1/responses        (OpenAI Responses: Codex CLI)
      - POST /v1/messages JSON    (Anthropic Messages: Claude Code)
      - POST /v1/messages SSE     (Anthropic Streaming: Claude Code)
      - Errores HTTP hostiles (400 JSON roto, 404 ruta inválida)
    """
    gw = UniversalHarnessGateway(
        GatewayConfig(
            host="127.0.0.1",
            port=0,  # puerto efímero del SO
            backend_url="http://127.0.0.1:11434",
            default_model="einsof-qwen-comm-slm:latest",
            request_timeout_s=60.0,
        )
    )
    models = gw.list_backend_models()
    if not models:
        pytest.skip("Ollama local :11434 no está activo en este host.")

    # Preferir el modelo más pequeño/rápido disponible para latencia determinista en silicio
    fast_model = next((m for m in models if "0.5b" in m or "comm-slm" in m or "1.5b" in m), models[0])
    gw.config.default_model = fast_model
    host, port = gw.start(blocking=False)
    base = f"http://{host}:{port}"

    def _req(method: str, path: str, body=None, raw_bytes=None):
        data = raw_bytes if raw_bytes is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        r = urllib.request.Request(f"{base}{path}", data=data, headers={"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace"), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="replace"), e.headers

    try:
        # 1. /health
        st, txt, _ = _req("GET", "/health")
        assert st == 200
        h = json.loads(txt)
        assert h["custom_loader_required"] is False
        assert h["backend_reachable"] is True
        assert h["models_count"] >= 1

        # 2. /v1/models
        st, txt, _ = _req("GET", "/v1/models")
        assert st == 200
        ml = json.loads(txt)
        assert ml["object"] == "list"
        assert len(ml["data"]) >= 2

        # 3. /v1/chat/completions (OpenAI Chat)
        st, txt, _ = _req(
            "POST",
            "/v1/chat/completions",
            {
                "model": fast_model,
                "messages": [{"role": "user", "content": "Reply with exactly OK"}],
                "max_tokens": 12,
                "temperature": 0.0,
            },
        )
        assert st == 200, txt
        chat = json.loads(txt)
        assert len(chat["choices"][0]["message"]["content"].strip()) > 0

        # 4. /v1/responses (Codex CLI)
        st, txt, _ = _req(
            "POST",
            "/v1/responses",
            {
                "model": "codex-alias-polydim",
                "input": "Reply with exactly OK",
                "max_output_tokens": 12,
                "temperature": 0.0,
            },
        )
        assert st == 200, txt
        resp_obj = json.loads(txt)
        assert resp_obj["object"] == "response"
        assert resp_obj["status"] == "completed"
        assert len(resp_obj["output_text"].strip()) > 0

        # 5. /v1/messages JSON (Claude Code)
        st, txt, _ = _req(
            "POST",
            "/v1/messages",
            {
                "model": "claude-sonnet-4-polydim",
                "max_tokens": 12,
                "temperature": 0.0,
                "messages": [{"role": "user", "content": "Reply with exactly OK"}],
            },
        )
        assert st == 200, txt
        anth = json.loads(txt)
        assert anth["type"] == "message"
        assert anth["role"] == "assistant"
        assert len(anth["content"][0]["text"].strip()) > 0

        # 6. /v1/messages SSE (Claude Code streaming)
        st, txt, hdrs = _req(
            "POST",
            "/v1/messages",
            {
                "model": "claude-sonnet-4-polydim",
                "max_tokens": 12,
                "temperature": 0.0,
                "stream": True,
                "messages": [{"role": "user", "content": "Reply with OK"}],
            },
        )
        assert st == 200
        assert "text/event-stream" in hdrs.get("Content-Type", "")
        assert "event: message_start" in txt and "event: message_stop" in txt

        # 7. Ataques hostiles HTTP
        st_bad_json, _, _ = _req("POST", "/v1/messages", raw_bytes=b"{not-valid-json")
        assert st_bad_json == 400
        st_404, _, _ = _req("GET", "/v1/nonexistent_endpoint")
        assert st_404 == 404
    finally:
        gw.stop()


def test_generate_and_validate_all_16_harnesses(tmp_path: Path):
    out_dir = tmp_path / "harness_configs"
    generated = generate_all_harness_configs(out_dir)
    assert set(generated.keys()) == set(SUPPORTED_HARNESSES)
    assert len(generated) == 16

    # Verificar sintaxis real de todos los JSON y TOML y ausencia de credenciales filtradas
    for harness, paths in generated.items():
        assert len(paths) >= 1
        for p_str in paths:
            p = Path(p_str)
            assert p.exists() and p.stat().st_size > 20
            txt = p.read_text(encoding="utf-8")
            assert "sk-or-v1-" not in txt and "sk-ant-" not in txt  # Regla 10 Anti-Leak
            if p.suffix == ".json":
                json.loads(txt)
            elif p.suffix == ".toml":
                parsed = tomllib.loads(txt)
                assert "model_providers" in parsed and "polydim" in parsed["model_providers"]

    matrix_md = out_dir / "STANDARD_HARNESS_MATRIX.md"
    assert matrix_md.exists()
    md = matrix_md.read_text(encoding="utf-8")
    for expected_name in (
        "Ollama",
        "Claude Code",
        "Codex CLI",
        "OpenClaw",
        "OpenCode",
        "Hermes Agent",
        "Hermes Desktop",
        "Droid",
        "Pi",
        "Oh My Pi",
        "Cline",
        "Copilot CLI",
        "DeepSeek Harness",
        "Qwen Code",
        "Terminal",
        "Antigravity",
    ):
        assert expected_name in md


def test_merge_peft_safetensors_dir_on_disk(tmp_path: Path):
    rng = np.random.default_rng(7)
    base_dir = tmp_path / "hf_base"
    adapter_dir = tmp_path / "peft_adapter"
    out_dir = tmp_path / "merged_standard"
    base_dir.mkdir()
    adapter_dir.mkdir()

    write_standard_safetensors(
        {
            "model.layers.0.self_attn.q_proj.weight": rng.standard_normal((64, 32)),
            "model.norm.weight": np.ones((32,), dtype=np.float32),
        },
        base_dir / "model.safetensors",
        storage_dtype="BF16",
    )
    (base_dir / "config.json").write_text(
        json.dumps({
            "architectures": ["LlamaForCausalLM"],
            "model_type": "llama",
            "auto_map": {"AutoModelForCausalLM": "custom_polydim.py"},
        }),
        encoding="utf-8",
    )

    write_standard_safetensors(
        {
            "base_model.model.layers.0.self_attn.q_proj.lora_A.weight": rng.standard_normal((4, 32)) * 0.05,
            "base_model.model.layers.0.self_attn.q_proj.lora_B.weight": rng.standard_normal((64, 4)) * 0.05,
        },
        adapter_dir / "adapter_model.safetensors",
        storage_dtype="F32",
    )
    (adapter_dir / "adapter_config.json").write_text(
        json.dumps({"peft_type": "LORA", "r": 4, "lora_alpha": 16}),
        encoding="utf-8",
    )

    cert = merge_peft_safetensors_dir(base_dir, adapter_dir, out_dir, apply_stiefel_retraction=True, storage_dtype="F32")
    assert cert["status"] == "CERTIFIED_STANDARD_SAFETENSORS"
    assert cert["audit"]["standard_compliant"] is True
    assert cert["audit"]["trust_remote_code_required"] is False
    assert "auto_map" in cert["stripped_custom_keys"]
    assert cert["max_stiefel_defect_fp64"] <= 1e-15

    loaded, meta = read_safetensors_dict(out_dir / "model.safetensors")
    assert "model.layers.0.self_attn.q_proj.weight" in loaded
    assert meta["custom_loader_required"] == "false"


@pytest.mark.slow
def test_gateway_tcp_loopback_ci_guaranteed():
    """Verifica el Gateway TCP completo sobre loopback incluso en entornos CI sin Ollama."""
    captured_requests = []

    class _LoopbackOpenAIHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/v1/models":
                body = json.dumps({"object": "list", "data": [{"id": "polydim-std-qwen2"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            clen = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(clen).decode("utf-8"))
            captured_requests.append(req)
            resp = {
                "id": "chatcmpl-loopback",
                "object": "chat.completion",
                "model": req.get("model", "polydim-std-qwen2"),
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls" if req.get("tools") else "stop",
                        "message": {
                            "role": "assistant",
                            "content": "SILICON_LOOPBACK_OK",
                            "tool_calls": [
                                {"id": "call_1", "type": "function", "function": {"name": req["tools"][0]["function"]["name"], "arguments": '{"x": 1}'}}
                            ] if req.get("tools") else [],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }
            raw = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackOpenAIHandler)
    b_host, b_port = srv.server_address[0], srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    gw = UniversalHarnessGateway(
        GatewayConfig(
            host="127.0.0.1",
            port=0,
            backend_url=f"http://{b_host}:{b_port}",
            backend_type="openai",
            default_model="polydim-std-qwen2",
            api_key="polydim-test-auth",
        )
    )
    gw_host, gw_port = gw.start(blocking=False)
    base = f"http://{gw_host}:{gw_port}"

    def _call(method: str, path: str, body=None, token="polydim-test-auth"):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode("utf-8"), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8"), e.headers

    try:
        # Auth guard
        st_unauth, _, _ = _call("GET", "/health", token="wrong-key")
        assert st_unauth == 401

        st, txt, _ = _call("GET", "/health")
        assert st == 200 and json.loads(txt)["custom_loader_required"] is False

        st, txt, _ = _call("POST", "/v1/responses", {"model": "gpt-5", "input": "ping"})
        assert st == 200 and json.loads(txt)["output_text"] == "SILICON_LOOPBACK_OK"

        st, txt, hdrs = _call(
            "POST",
            "/v1/messages",
            {
                "model": "claude-sonnet-4",
                "max_tokens": 32,
                "stream": True,
                "tools": [{"name": "check", "description": "d", "input_schema": {"type": "object"}}],
                "messages": [{"role": "user", "content": "run"}],
            },
        )
        assert st == 200
        assert "text/event-stream" in hdrs.get("Content-Type", "")
        assert "input_json_delta" in txt and "message_stop" in txt
        assert captured_requests[-1]["model"] == "polydim-std-qwen2"
    finally:
        gw.stop()
        srv.shutdown()
        srv.server_close()
