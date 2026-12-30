#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
POLYDIM Universal Standard Harness Gateway (Zero-Dependency)
============================================================
Proxy/Pasarela HTTP multi-protocolo en biblioteca estándar Python (0 dependencias pip)
que expone CUALQUIER modelo estándar en formato `GGUF` (Ollama / llama-server / LM Studio)
o `safetensors` (vLLM / SGLang / TGI / OpenAI-compat) simultáneamente en:

  1. OpenAI Chat Completions API  : POST /v1/chat/completions  (Codex, OpenCode, OpenClaw,
                                    Hermes Agent/Desktop, Droid, Pi, Oh My Pi, Cline,
                                    Copilot CLI, DeepSeek Harness, Qwen Code, Terminal)
  2. OpenAI Responses API         : POST /v1/responses         (Codex CLI moderno, Agents SDK)
  3. Anthropic Messages API       : POST /v1/messages          (Claude Code — JSON + SSE + Tools)
  4. OpenAI Models Discovery      : GET  /v1/models
  5. Ollama Native Passthrough    : GET  /api/tags, POST /api/chat, POST /api/generate
  6. Health & Standard Proof      : GET  /health

El harness del usuario NUNCA necesita cargadores personalizados: el backend carga
GGUF o safetensors estándar y esta pasarela normaliza los protocolos de red.
"""

from __future__ import annotations

import argparse
import ipaddress
import hmac
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class GatewayConfig:
    host: str = "127.0.0.1"
    port: int = 11435
    backend_url: str = "http://127.0.0.1:11434"
    backend_type: str = "auto"  # auto | ollama | openai
    default_model: str = "einsof-qwen-comm-slm:latest"
    api_key: str = ""  # Opcional; si vacío acepta cualquier key local (p.ej. polydim-local)
    map_unknown_models: bool = True  # Si un harness pide claude-sonnet-4 / gpt-5 / polydim, mapea al modelo estándar local
    request_timeout_s: float = 180.0
    max_body_bytes: int = 16 * 1024 * 1024


# ==============================================================================
# TRADUCTORES PUROS DE PROTOCOLO (SIN ESTADO, TESTEABLES EN SILICIO)
# ==============================================================================
def _extract_text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for blk in content:
            if isinstance(blk, str):
                parts.append(blk)
            elif isinstance(blk, dict):
                btype = blk.get("type", "")
                if btype in ("text", "input_text", "output_text"):
                    parts.append(str(blk.get("text", "")))
                elif btype == "tool_result":
                    parts.append(_extract_text_from_content(blk.get("content", "")))
        return "\n".join(p for p in parts if p)
    return str(content) if content is not None else ""


def anthropic_to_openai_request(payload: Dict[str, Any], resolved_model: str) -> Dict[str, Any]:
    """Traduce una petición Anthropic `/v1/messages` (Claude Code) a OpenAI `/v1/chat/completions`."""
    oai_messages: List[Dict[str, Any]] = []

    sys_field = payload.get("system")
    if sys_field:
        sys_txt = _extract_text_from_content(sys_field)
        if sys_txt:
            oai_messages.append({"role": "system", "content": sys_txt})

    for msg in payload.get("messages") or []:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if isinstance(content, str):
            oai_messages.append({"role": role, "content": content})
            continue
        if not isinstance(content, list):
            oai_messages.append({"role": role, "content": str(content)})
            continue

        text_parts: List[str] = []
        tool_calls: List[Dict[str, Any]] = []
        tool_results: List[Dict[str, Any]] = []

        for blk in content:
            if not isinstance(blk, dict):
                text_parts.append(str(blk))
                continue
            btype = blk.get("type")
            if btype == "text":
                text_parts.append(str(blk.get("text", "")))
            elif btype == "tool_use":
                tool_calls.append({
                    "id": str(blk.get("id") or f"call_{uuid.uuid4().hex[:12]}"),
                    "type": "function",
                    "function": {
                        "name": str(blk.get("name", "")),
                        "arguments": json.dumps(blk.get("input", {}), ensure_ascii=False),
                    },
                })
            elif btype == "tool_result":
                tool_results.append({
                    "role": "tool",
                    "tool_call_id": str(blk.get("tool_use_id", "")),
                    "content": _extract_text_from_content(blk.get("content", "")),
                })

        if role == "assistant" and tool_calls:
            oai_msg: Dict[str, Any] = {
                "role": "assistant",
                "content": "\n".join(text_parts) if text_parts else None,
                "tool_calls": tool_calls,
            }
            oai_messages.append(oai_msg)
        elif text_parts:
            oai_messages.append({"role": role, "content": "\n".join(text_parts)})

        for tr in tool_results:
            oai_messages.append(tr)

    out: Dict[str, Any] = {
        "model": resolved_model,
        "messages": oai_messages,
        "stream": False,  # La pasarela emite SSE Anthropic determinista sobre la respuesta consolidada
    }
    if "max_tokens" in payload and payload["max_tokens"] is not None:
        out["max_tokens"] = int(payload["max_tokens"])
    if "temperature" in payload and payload["temperature"] is not None:
        out["temperature"] = float(payload["temperature"])
    if "top_p" in payload and payload["top_p"] is not None:
        out["top_p"] = float(payload["top_p"])
    if payload.get("stop_sequences"):
        out["stop"] = payload["stop_sequences"]

    if payload.get("tools"):
        oai_tools = []
        for t in payload["tools"]:
            if not isinstance(t, dict):
                continue
            oai_tools.append({
                "type": "function",
                "function": {
                    "name": t.get("name", ""),
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema", {"type": "object", "properties": {}}),
                },
            })
        if oai_tools:
            out["tools"] = oai_tools

    return out


def openai_to_anthropic_response(oai_resp: Dict[str, Any], requested_model: str) -> Dict[str, Any]:
    """Traduce una respuesta OpenAI `/v1/chat/completions` al contrato Anthropic `/v1/messages`."""
    choices = oai_resp.get("choices") or []
    choice = choices[0] if choices else {}
    msg = choice.get("message") or {}
    finish_reason = choice.get("finish_reason") or "stop"

    content_blocks: List[Dict[str, Any]] = []
    txt = msg.get("content")
    if isinstance(txt, str) and txt:
        content_blocks.append({"type": "text", "text": txt})

    tool_calls = msg.get("tool_calls") or []
    for tc in tool_calls:
        fn = tc.get("function") or {}
        raw_args = fn.get("arguments", "{}")
        try:
            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
        except Exception:
            parsed_args = {"raw": str(raw_args)}
        content_blocks.append({
            "type": "tool_use",
            "id": str(tc.get("id") or f"toolu_{uuid.uuid4().hex[:12]}"),
            "name": str(fn.get("name", "")),
            "input": parsed_args,
        })

    if not content_blocks:
        content_blocks.append({"type": "text", "text": ""})

    stop_map = {
        "stop": "end_turn",
        "length": "max_tokens",
        "tool_calls": "tool_use",
        "function_call": "tool_use",
    }
    stop_reason = "tool_use" if tool_calls else stop_map.get(finish_reason, "end_turn")
    usage = oai_resp.get("usage") or {}

    return {
        "id": f"msg_{uuid.uuid4().hex[:20]}",
        "type": "message",
        "role": "assistant",
        "model": requested_model,
        "content": content_blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens", 0)),
            "output_tokens": int(usage.get("completion_tokens", 0)),
        },
    }


def format_anthropic_sse(anth_msg: Dict[str, Any]) -> bytes:
    """Serializa un mensaje Anthropic completo como flujo SSE conforme al SDK de Claude Code."""
    events: List[str] = []

    def _emit(ev: str, obj: Dict[str, Any]) -> None:
        events.append(f"event: {ev}\ndata: {json.dumps(obj, ensure_ascii=False)}\n\n")

    start_msg = dict(anth_msg)
    start_msg["content"] = []
    start_msg["stop_reason"] = None
    _emit("message_start", {"type": "message_start", "message": start_msg})

    for idx, blk in enumerate(anth_msg.get("content") or []):
        btype = blk.get("type")
        if btype == "text":
            _emit("content_block_start", {"type": "content_block_start", "index": idx, "content_block": {"type": "text", "text": ""}})
            _emit("content_block_delta", {"type": "content_block_delta", "index": idx, "delta": {"type": "text_delta", "text": blk.get("text", "")}})
            _emit("content_block_stop", {"type": "content_block_stop", "index": idx})
        elif btype == "tool_use":
            _emit("content_block_start", {
                "type": "content_block_start",
                "index": idx,
                "content_block": {"type": "tool_use", "id": blk.get("id", ""), "name": blk.get("name", ""), "input": {}},
            })
            _emit("content_block_delta", {
                "type": "content_block_delta",
                "index": idx,
                "delta": {"type": "input_json_delta", "partial_json": json.dumps(blk.get("input", {}), ensure_ascii=False)},
            })
            _emit("content_block_stop", {"type": "content_block_stop", "index": idx})

    _emit("message_delta", {
        "type": "message_delta",
        "delta": {"stop_reason": anth_msg.get("stop_reason", "end_turn"), "stop_sequence": None},
        "usage": {"output_tokens": int((anth_msg.get("usage") or {}).get("output_tokens", 0))},
    })
    _emit("message_stop", {"type": "message_stop"})
    return "".join(events).encode("utf-8")


def responses_to_chat_request(payload: Dict[str, Any], resolved_model: str) -> Dict[str, Any]:
    """Traduce OpenAI Responses API (`/v1/responses`, Codex CLI) a `/v1/chat/completions`."""
    messages: List[Dict[str, Any]] = []
    if payload.get("instructions"):
        messages.append({"role": "system", "content": str(payload["instructions"])})

    inp = payload.get("input", "")
    if isinstance(inp, str):
        messages.append({"role": "user", "content": inp})
    elif isinstance(inp, list):
        for item in inp:
            if isinstance(item, str):
                messages.append({"role": "user", "content": item})
            elif isinstance(item, dict):
                role = item.get("role", "user")
                messages.append({"role": role, "content": _extract_text_from_content(item.get("content", ""))})

    out: Dict[str, Any] = {
        "model": resolved_model,
        "messages": messages,
        "stream": False,
    }
    if payload.get("max_output_tokens") is not None:
        out["max_tokens"] = int(payload["max_output_tokens"])
    if payload.get("temperature") is not None:
        out["temperature"] = float(payload["temperature"])
    return out


def chat_to_responses_payload(oai_resp: Dict[str, Any], requested_model: str) -> Dict[str, Any]:
    """Traduce una respuesta `/v1/chat/completions` al formato OpenAI Responses API (`/v1/responses`)."""
    choices = oai_resp.get("choices") or []
    msg = (choices[0].get("message") or {}) if choices else {}
    text = str(msg.get("content") or "")
    usage = oai_resp.get("usage") or {}
    resp_id = f"resp_{uuid.uuid4().hex[:20]}"
    msg_id = f"msg_{uuid.uuid4().hex[:20]}"
    return {
        "id": resp_id,
        "object": "response",
        "created_at": int(time.time()),
        "status": "completed",
        "model": requested_model,
        "output": [
            {
                "id": msg_id,
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "output_text": text,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens", 0)),
            "output_tokens": int(usage.get("completion_tokens", 0)),
            "total_tokens": int(usage.get("total_tokens", 0)),
        },
    }


# ==============================================================================
# SERVIDOR HTTP MULTI-PROTOCOLO
# ==============================================================================
class UniversalHarnessGateway:
    """Servidor HTTP local que expone modelos estándar GGUF/safetensors para 16+ harnesses."""

    def __init__(self, config: Optional[GatewayConfig] = None):
        self.config = config or GatewayConfig()
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def _http_json(self, method: str, url: str, body: Optional[Dict[str, Any]] = None) -> Tuple[int, Dict[str, Any]]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            from talos_tap._security import read_bounded_bytes, safe_http_open

            with safe_http_open(
                req,
                timeout=self.config.request_timeout_s,
                allow_redirects=False,
                respect_env_proxy_for_external=True,
            ) as resp:
                raw = read_bounded_bytes(resp, max_bytes=16 * 1024 * 1024).decode("utf-8", errors="replace")
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            from talos_tap._security import read_bounded_error

            raw = read_bounded_error(err)
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = {"error": raw or str(err)}
            return err.code, parsed

    def list_backend_models(self) -> List[str]:
        base = self.config.backend_url.rstrip("/")
        # Intentar Ollama /api/tags primero si backend_type es auto u ollama
        if self.config.backend_type in ("auto", "ollama"):
            try:
                status, data = self._http_json("GET", f"{base}/api/tags")
                if status == 200 and isinstance(data.get("models"), list):
                    return [str(m.get("name")) for m in data["models"] if m.get("name")]
            except Exception:
                pass
        # Intentar OpenAI /v1/models (vLLM, llama-server, SGLang, LM Studio)
        try:
            status, data = self._http_json("GET", f"{base}/v1/models")
            if status == 200 and isinstance(data.get("data"), list):
                return [str(m.get("id")) for m in data["data"] if m.get("id")]
        except Exception:
            pass
        return []

    def resolve_model(self, requested: Optional[str]) -> str:
        req_m = (requested or "").strip()
        available = self.list_backend_models()
        if req_m and req_m in available:
            return req_m
        if req_m and not self.config.map_unknown_models:
            return req_m
        if self.config.default_model and (not available or self.config.default_model in available):
            return self.config.default_model
        if available:
            return available[0]
        return req_m or self.config.default_model

    def forward_chat_completions(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        base = self.config.backend_url.rstrip("/")
        clean = dict(payload)
        if "max_completion_tokens" in clean and "max_tokens" not in clean:
            clean["max_tokens"] = clean.pop("max_completion_tokens")
        clean["model"] = self.resolve_model(clean.get("model"))
        return self._http_json("POST", f"{base}/v1/chat/completions", clean)

    def _make_handler(self):
        gw = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, obj: Dict[str, Any]) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("X-Polydim-Standard-Loader", "none")
                self.end_headers()
                self.wfile.write(raw)

            def _send_bytes(self, code: int, raw: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("X-Polydim-Standard-Loader", "none")
                self.end_headers()
                self.wfile.write(raw)

            def _check_auth(self) -> bool:
                if not gw.config.api_key:
                    return True
                expected = gw.config.api_key.encode("utf-8")
                auth = self.headers.get("Authorization", "")
                xkey = self.headers.get("x-api-key", "")
                bearer = auth[7:] if auth.startswith("Bearer ") else ""
                ok_bearer = hmac.compare_digest(bearer.encode("utf-8"), expected)
                ok_xkey = hmac.compare_digest(xkey.encode("utf-8"), expected)
                if ok_bearer or ok_xkey:
                    return True
                self._send_json(401, {"error": {"message": "Unauthorized", "type": "authentication_error"}})
                return False

            def _read_json_body(self) -> Tuple[Optional[Dict[str, Any]], Optional[int]]:
                try:
                    clen = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return None, 400
                if clen < 0 or clen > gw.config.max_body_bytes:
                    return None, 413
                raw = self.rfile.read(clen) if clen > 0 else b"{}"
                try:
                    obj = json.loads(raw.decode("utf-8"))
                    if not isinstance(obj, dict):
                        return None, 400
                    return obj, None
                except Exception:
                    return None, 400

            def do_GET(self) -> None:
                if not self._check_auth():
                    return
                path = self.path.split("?", 1)[0]
                if path == "/health":
                    models = gw.list_backend_models()
                    self._send_json(200, {
                        "status": "ok",
                        "custom_loader_required": False,
                        "standard_formats": ["gguf", "safetensors"],
                        "protocols": ["openai_chat", "openai_responses", "anthropic_messages", "ollama_native"],
                        "backend_url": gw.config.backend_url,
                        "backend_reachable": len(models) > 0,
                        "models_count": len(models),
                        "default_model": gw.resolve_model(None),
                    })
                    return
                if path == "/v1/models":
                    models = gw.list_backend_models()
                    now = int(time.time())
                    items = [
                        {"id": m, "object": "model", "created": now, "owned_by": "polydim-standard"}
                        for m in models
                    ]
                    if "polydim-default" not in models:
                        items.insert(0, {"id": "polydim-default", "object": "model", "created": now, "owned_by": "polydim-standard"})
                    self._send_json(200, {"object": "list", "data": items})
                    return
                if path == "/api/tags":
                    try:
                        status, data = gw._http_json("GET", f"{gw.config.backend_url.rstrip('/')}/api/tags")
                        self._send_json(status, data)
                    except Exception as exc:
                        self._send_json(502, {"error": f"Backend unreachable: {exc}"})
                    return
                self._send_json(404, {"error": {"message": f"Unknown endpoint: {path}", "type": "not_found"}})

            def do_POST(self) -> None:
                if not self._check_auth():
                    return
                path = self.path.split("?", 1)[0]
                body, err_code = self._read_json_body()
                if err_code is not None or body is None:
                    self._send_json(err_code or 400, {"error": {"message": "Invalid or oversized JSON body", "type": "invalid_request_error"}})
                    return

                try:
                    if path == "/v1/chat/completions":
                        is_stream = bool(body.get("stream", False))
                        req_body = dict(body)
                        req_body["stream"] = False
                        status, oai_resp = gw.forward_chat_completions(req_body)
                        if status != 200 or not is_stream:
                            self._send_json(status, oai_resp)
                            return
                        # Emitir SSE OpenAI estándar
                        choices = oai_resp.get("choices") or []
                        msg = (choices[0].get("message") or {}) if choices else {}
                        chunk = {
                            "id": oai_resp.get("id", f"chatcmpl-{uuid.uuid4().hex[:12]}"),
                            "object": "chat.completion.chunk",
                            "created": int(time.time()),
                            "model": oai_resp.get("model", gw.config.default_model),
                            "choices": [{"index": 0, "delta": {"role": "assistant", "content": msg.get("content", "")}, "finish_reason": "stop"}],
                        }
                        sse = f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode("utf-8")
                        self._send_bytes(200, sse, "text/event-stream; charset=utf-8")
                        return

                    if path == "/v1/responses":
                        requested_model = str(body.get("model") or gw.config.default_model)
                        resolved = gw.resolve_model(requested_model)
                        chat_req = responses_to_chat_request(body, resolved)
                        status, oai_resp = gw.forward_chat_completions(chat_req)
                        if status != 200:
                            self._send_json(status, oai_resp)
                            return
                        resp_obj = chat_to_responses_payload(oai_resp, requested_model)
                        if body.get("stream"):
                            sse = (
                                f"event: response.output_text.delta\ndata: {json.dumps({'type': 'response.output_text.delta', 'delta': resp_obj['output_text']}, ensure_ascii=False)}\n\n"
                                f"event: response.completed\ndata: {json.dumps({'type': 'response.completed', 'response': resp_obj}, ensure_ascii=False)}\n\n"
                            ).encode("utf-8")
                            self._send_bytes(200, sse, "text/event-stream; charset=utf-8")
                        else:
                            self._send_json(200, resp_obj)
                        return

                    if path == "/v1/messages":
                        requested_model = str(body.get("model") or gw.config.default_model)
                        resolved = gw.resolve_model(requested_model)
                        oai_req = anthropic_to_openai_request(body, resolved)
                        status, oai_resp = gw.forward_chat_completions(oai_req)
                        if status != 200:
                            self._send_json(status, {"type": "error", "error": {"type": "api_error", "message": str(oai_resp)}})
                            return
                        anth_resp = openai_to_anthropic_response(oai_resp, requested_model)
                        if body.get("stream"):
                            self._send_bytes(200, format_anthropic_sse(anth_resp), "text/event-stream; charset=utf-8")
                        else:
                            self._send_json(200, anth_resp)
                        return

                    if path in ("/api/chat", "/api/generate", "/api/show"):
                        req_body = dict(body)
                        if "model" in req_body:
                            req_body["model"] = gw.resolve_model(req_body.get("model"))
                        req_body["stream"] = False
                        status, data = gw._http_json("POST", f"{gw.config.backend_url.rstrip('/')}{path}", req_body)
                        self._send_json(status, data)
                        return

                    self._send_json(404, {"error": {"message": f"Unknown endpoint: {path}", "type": "not_found"}})
                except Exception as exc:
                    self._send_json(502, {"error": {"message": f"Upstream backend error: {exc}", "type": "bad_gateway"}})

        return _Handler

    def start(self, blocking: bool = False) -> Tuple[str, int]:
        self._server = ThreadingHTTPServer((self.config.host, self.config.port), self._make_handler())
        bound_host, bound_port = self._server.server_address[0], int(self._server.server_address[1])
        if blocking:
            try:
                self._server.serve_forever()
            finally:
                self._server.server_close()
        else:
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
        return bound_host, bound_port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None


def _is_loopback_host(host: str) -> bool:
    """True solo para hosts de loopback (127.0.0.0/8, ::1, localhost)."""
    h = (host or "").strip().strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="POLYDIM Universal Standard Harness Gateway (OpenAI + Anthropic + Ollama)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=11435)
    parser.add_argument("--backend", default="http://127.0.0.1:11434")
    parser.add_argument("--backend-type", choices=("auto", "ollama", "openai"), default="auto")
    parser.add_argument("--default-model", default="einsof-qwen-comm-slm:latest")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--strict-model-names", action="store_true")
    args = parser.parse_args(argv)

    if not args.api_key and not _is_loopback_host(args.host):
        print(
            f"[POLYDIM-GATEWAY] ERROR: --host {args.host} no es loopback y no se definio --api-key. "
            "Abortando (fail-closed): use --api-key <clave> o --host 127.0.0.1.",
            file=sys.stderr,
            flush=True,
        )
        return 2

    cfg = GatewayConfig(
        host=args.host,
        port=args.port,
        backend_url=args.backend,
        backend_type=args.backend_type,
        default_model=args.default_model,
        api_key=args.api_key,
        map_unknown_models=not args.strict_model_names,
    )
    gw = UniversalHarnessGateway(cfg)
    print(
        f"[POLYDIM-GATEWAY] Listening on http://{cfg.host}:{cfg.port} -> backend={cfg.backend_url} "
        f"(default_model={cfg.default_model}, custom_loader=NONE)",
        flush=True,
    )
    gw.start(blocking=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
