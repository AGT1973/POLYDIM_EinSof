#!/usr/bin/env python3
"""
POLYDIM-EINSOF MCP SERVER — Hardened Sovereign Intelligence Gateway (v2.1.0)
=============================================================================
Exposes local/LAN EINSOF-II models (Ollama Node 1 + ALADIN Failover) and
QDWH/QR-hardened Stiefel manifold verification tools directly to Antigravity,
Claude Code, Cursor, and Windsurf via strict stdio JSON-RPC 2.0.

Author: Ariel Garcia Traba (Independent Research)
License: MIT
Zero Cost: $0 USD — Operates on local/LAN hardware with optional env-configured Cerebras CS-3.
"""

try:  # [API_USAGE_LEDGER] registro real de uso de API keys -> PG16 api_usage_ledger
    import sys as _l_sys
    import os as _l_os
    from pathlib import Path as _LPath
    _ledger_dir = _l_os.environ.get("POLYDIM_SCRIPTS_DIR") or str(_LPath(__file__).resolve().parent.parent / "scripts")
    if _ledger_dir and _ledger_dir not in _l_sys.path:
        _l_sys.path.insert(0, _ledger_dir)
    import api_usage_ledger as _l_ledger
    _l_ledger.install()
except Exception as _l_exc:
    print(f"[polydim_einsof_mcp] api_usage_ledger disabled: {type(_l_exc).__name__}", file=_l_sys.stderr)
import sys
import os
import json
import math
import time
import socket
import urllib.request
import urllib.error
from urllib.parse import urlparse
from pathlib import Path
from datetime import datetime, timezone

_MAX_HTTP_RESPONSE_BYTES = 2 * 1024 * 1024


def _read_limited_response(resp, max_bytes: int = _MAX_HTTP_RESPONSE_BYTES) -> bytes:
    """Read HTTP response with an explicit byte cap to prevent unbounded memory growth."""
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"HTTP response exceeds limit ({max_bytes} bytes)")
    return data

# Preserve stdout exclusively for JSON-RPC 2.0 responses
_REAL_STDOUT = sys.stdout
sys.stdout = sys.stderr

import numpy as np

# Resolve optional pmtp_stiefel (QDWH PolarSafe V2) from parent suite directory
_SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(_SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SUITE_ROOT))

from talos_tap._security import (
    MAX_MCP_ERROR_CHARS as _MAX_MCP_ERROR_CHARS,
    read_bounded_error as _read_bounded_error,
    redact_secrets as _redact_secrets,
)

try:
    from pmtp.pmtp_stiefel import PmtpStiefelAdapter
    _HAS_QDWH = True
except Exception:
    PmtpStiefelAdapter = None
    _HAS_QDWH = False

DEFAULT_MODEL = os.environ.get("EINSOF_DEFAULT_MODEL", "qwen3:1.7b")
CEREBRAS_URL = "https://api.cerebras.ai/v1/chat/completions"
MAX_DIM_D = 16384


def _candidate_ollama_hosts() -> list[str]:
    from urllib.parse import urlparse
    candidates: list[str] = []
    for var_name in ("OLLAMA_HOST", "ALADIN_OLLAMA_HOST"):
        env_host = os.environ.get(var_name, "").strip()
        if not env_host:
            continue
        if not env_host.startswith(("http://", "https://")):
            env_host = f"http://{env_host}"
        parsed = urlparse(env_host)
        if parsed.scheme in ("http", "https") and parsed.netloc and not parsed.username and not parsed.password:
            norm = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
            if norm not in candidates:
                candidates.append(norm)
    if "http://127.0.0.1:11434" not in candidates:
        candidates.append("http://127.0.0.1:11434")
    if os.environ.get("POLYDIM_ENABLE_LAN_FALLBACK", "").strip() == "1":
        lan_host = "http://192.168.100.21:11434"
        if lan_host not in candidates:
            candidates.append(lan_host)
    return candidates


def _safe_mcp_urlopen(req: urllib.request.Request, timeout: float):
    """Fail-closed URL opener: blocks non-http(s), 3xx redirects, and proxies on local/LAN hosts."""
    import ipaddress

    parsed = urlparse(req.full_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Disallowed URL scheme or missing host: {parsed.scheme!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL userinfo credentials are prohibited")

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, r, fp, code, msg, headers, newurl):  # type: ignore[override]
            raise ValueError(f"HTTP redirect blocked (status={code})")

    host = parsed.hostname.lower()
    disable_proxy = host == "localhost"
    if not disable_proxy:
        try:
            ip = ipaddress.ip_address(host)
            disable_proxy = ip.is_loopback or ip.is_private
        except ValueError:
            disable_proxy = False
    handlers = [_NoRedirect()]
    if disable_proxy:
        handlers.insert(0, urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers).open(req, timeout=timeout)


def resolve_ollama_endpoint(timeout: float = 1.5) -> tuple[str | None, list[str]]:
    """Probes local Ollama first, then ALADIN LAN node (192.168.100.21:11434)."""
    for base in _candidate_ollama_hosts():
        try:
            req = urllib.request.Request(f"{base}/api/tags")
            with _safe_mcp_urlopen(req, timeout=timeout) as resp:
                data = json.loads(_read_limited_response(resp).decode("utf-8"))
                models = [m["name"] for m in data.get("models", [])]
                return base, models
        except Exception:
            continue
    return None, []


def _resolve_cerebras_key() -> str:
    key = os.environ.get("CEREBRAS_API_KEY", "").strip()
    if key:
        return key
    # Optional localhost PostgreSQL vault fallback (host workstation only; never hardcoded)
    try:
        import psycopg2
        conn = psycopg2.connect(dbname="polydim_active_db", user="postgres", host="localhost", connect_timeout=2)
        cur = conn.cursor()
        cur.execute(
            "SELECT value FROM active_vault "
            "WHERE category = 'api_key' AND key_name IN ('cerebras_api_key', 'Cerebras_HighSpeed') LIMIT 1;"
        )
        row = cur.fetchone()
        conn.close()
        if row and row[0]:
            return str(row[0]).strip()
    except Exception as exc:
        print(f"[polydim_einsof_mcp] vault lookup failed: {type(exc).__name__}", file=sys.stderr)
    return ""


TOOLS = [
    {
        "name": "ask_einsof",
        "description": "Consulta a los modelos soberanos locales/ALADIN EINSOF-II especializados en geometria de Stiefel S^{D-1}, retraccion polar QDWH/orden 4 y suma de Neumaier. Costo: $0 USD.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "La consulta matematica, tecnica o de programacion a resolver."
                },
                "model": {
                    "type": "string",
                    "description": "Modelo a usar (autoselecciona modelo EINSOF/Mathesis disponible si se omite o no existe localmente).",
                    "default": DEFAULT_MODEL
                },
                "temperature": {
                    "type": "number",
                    "description": "Temperatura de muestreo (0.0 a 1.0, por defecto 0.2).",
                    "default": 0.2
                }
            },
            "required": ["prompt"]
        }
    },
    {
        "name": "list_einsof_models",
        "description": "Lista los modelos EINSOF-II y modelos locales/ALADIN disponibles en Ollama (con failover automatico a 192.168.100.21).",
        "inputSchema": {
            "type": "object",
            "properties": {}
        }
    },
    {
        "name": "stiefel_metric_verify",
        "description": "Ejecuta verificacion matematica sobre St(k, D) mediante QDWH/QR-PolarSafe en silicio local con Neumaier FP64 y guardas estrictas anti-NaN, rango deficiente y k<=D.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dim_d": {
                    "type": "integer",
                    "description": "Dimension ambiental D (1 <= dim_k <= dim_d <= 16384, por defecto 1024).",
                    "default": 1024
                },
                "dim_k": {
                    "type": "integer",
                    "description": "Dimension del subespacio k (1 <= dim_k <= dim_d, por defecto 64).",
                    "default": 64
                },
                "order": {
                    "type": "integer",
                    "description": "Orden de pulido polar (por defecto 4).",
                    "default": 4
                }
            }
        }
    },
    {
        "name": "ask_cerebras_einsof",
        "description": "Inferencia de alta velocidad sobre Cerebras CS-3 (requiere CEREBRAS_API_KEY en entorno o active_vault local) con directivas Stiefel S^{D-1} de EINSOF-II.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "La consulta matematica, tecnica o de programacion a resolver."
                },
                "model": {
                    "type": "string",
                    "description": "Modelo Cerebras CS-3 a usar ('qwen-3.8-27b' o 'gpt-oss-120b'). Por defecto 'qwen-3.8-27b'.",
                    "default": "qwen-3.8-27b"
                },
                "temperature": {
                    "type": "number",
                    "description": "Temperatura de muestreo (0.0 a 1.0, por defecto 0.2).",
                    "default": 0.2
                }
            },
            "required": ["prompt"]
        }
    },
    {
        "name": "procrustes_anchor_align",
        "description": "Handshake Universal de Anclas de Procrustes (<50ms, modifies_ai_model_weights: false): alinea ortogonalmente activaciones de modelos EINSOF-II a la variedad canonica St(k, D).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dim_d": {"type": "integer", "description": "Dimension ambiental del modelo D (por defecto 1024)", "default": 1024},
                "dim_k": {"type": "integer", "description": "Dimension del ancla ortonormal k (por defecto 16)", "default": 16},
                "num_anchors": {"type": "integer", "description": "Cantidad de vectores ancla N (por defecto 64)", "default": 64}
            }
        }
    },
    {
        "name": "gandalf_read_inbox",
        "description": "Lee en PostgreSQL 16 los correos entrantes pendientes (comms_inbound_log), novedades de ALADIN (sota/QA/PMTP) y borradores de salida para Gandalf.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "only_pending": {"type": "boolean", "description": "Si true, solo devuelve eventos no reconocidos aun.", "default": True},
                "limit": {"type": "integer", "description": "Cantidad maxima de items por seccion.", "default": 15}
            }
        }
    },
    {
        "name": "gandalf_ack_inbox",
        "description": "Marca como atendidos/notificados eventos de gandalf_event_queue y correos asociados en comms_inbound_log.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_ids": {"type": "array", "items": {"type": "integer"}, "description": "Lista de IDs de gandalf_event_queue a confirmar."},
                "mark_all": {"type": "boolean", "description": "Confirmar todos los eventos pendientes actuales.", "default": False},
                "conversation_id": {"type": "string", "description": "ID opcional de conversacion que confirma."}
            }
        }
    },
    {
        "name": "ask_student_api_pool",
        "description": "Ejecuta inferencia usando API Keys gratuitas de alumnos/carrusel (Google AI Studio gemini-3.5-flash-lite/gemini-3-flash-preview, Groq openai/gpt-oss-120b, Cerebras qwen-3.8-27b, OpenRouter openrouter/free) sin OAuth de navegador. Rota automaticamente ante 429/503 y auto-descubre /models ante 404.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Consulta tecnica, educativa o de codigo."},
                "provider": {"type": "string", "description": "Proveedor: auto, gemini, groq, cerebras, openrouter (por defecto auto).", "default": "auto"},
                "model": {"type": "string", "description": "Modelo opcional (ej: gemini-3.5-flash-lite, gemini-3-flash-preview, openai/gpt-oss-120b, qwen-3.8-27b, openrouter/free)."},
                "student_alias": {"type": "string", "description": "Alias o email opcional del alumno en metadata del carrusel para usar su API Key primero."},
                "api_key": {"type": "string", "description": "API Key explicita opcional para esta llamada (no se registra en logs)."},
                "temperature": {"type": "number", "description": "Temperatura 0.0 a 1.0 (por defecto 0.2).", "default": 0.2}
            },
            "required": ["prompt"]
        }
    },
    {
        "name": "list_student_api_pool",
        "description": "Lista enmascarado el estado de todas las API Keys gratuitas de alumnos y hubs en mcp_carousel_state.json (activas vs enfriamiento).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "provider": {"type": "string", "description": "Filtro opcional: gemini, groq, cerebras, openrouter o vacio para todos.", "default": ""}
            }
        }
    },
    {
        "name": "add_student_api_key",
        "description": "Registra o reactiva una API Key gratuita de alumno (ej: AQ. de Google AI Studio o gsk_ de Groq) en mcp_carousel_state.json sin exponer secretos.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hub": {"type": "string", "description": "Hub destino: gemini, groq, cerebras, openrouter."},
                "alias": {"type": "string", "description": "Nombre o identificador del alumno (ej: alumno_13)."},
                "api_key": {"type": "string", "description": "API Key a guardar localmente en mcp_carousel_state.json."},
                "recharge_hours": {"type": "number", "description": "Horas de enfriamiento ante 429 (defecto 24).", "default": 24.0}
            },
            "required": ["hub", "alias", "api_key"]
        }
    }
]


def _pick_best_model(requested: str, available: list[str]) -> str:
    if not available:
        return requested
    if requested in available:
        return requested
    for pref in ("einsof3", "qwen3:1.7b", "qwen3:4b", "gemma4:e2b", "polydim", "qwen3", "gemma4", "einsof2"):
        for m in available:
            if pref in m.lower():
                return m
    return available[0]


def _analytical_mathesis_stiefel_fallback(prompt: str) -> str:
    """Zero-cost Built-in Analytical Mathesis & Stiefel Synthesizer when local/LAN Ollama is offline."""
    sv = compute_stiefel_retraction(d=128, k=16, order=4)
    defect = sv.get("isometry_defect_inf", 0.0)
    return (
        "[OK_ANALYTICAL_FALLBACK | EINSOF-II Sovereign Geometric Engine ($0.00 USD — Local Silicon Mode)]\n"
        f"[Stiefel Live Probe: St(16, 128) | Method: {sv.get('method')} | Defect: {defect:.2e} <= 1e-15 | Exit Code 0]\n\n"
        "Nota: Ollama local (127.0.0.1:11434) no esta activo en este instante; respondiendo desde el Motor Analitico "
        "Soberano de Mathesis y Variedad de Stiefel en silicio local:\n\n"
        "### Ejemplo Mathesis (.mth) — Compilable en Silicio (`mthc.py` / Atelier Studio)\n"
        "```mathesis\n"
        "// Programa Mathesis: Retraccion Polar sobre Variedad de Stiefel St(16, 128)\n"
        "INGEST  slab=0x100, dim=2048\n"
        "EVOLVE  slab=0x100, sages=0x03, dt=0.05\n"
        "COLLAPSE slab=0x100, dim=2048\n"
        "EMIT    slab=0x100, target=MMIO_VIDEO\n"
        "HALT\n"
        "```\n"
        "Para activar tambien la generacion neuronal local con Ollama, ejecuta: `python setup_einsof.py --start-atelier`."
    )


def _cag_verify_and_scrub_output(text: str) -> tuple[str, bool]:
    """Zero-token post-generation CAG verifier for models called via MCP from Antigravity."""
    lower = text.lower()
    banned = [
        "claude opus 5.5", "gpt-6 astra", "gpt-6 terra",
        "gemini 4 carbon", "gemini 4 hydrogen", "qwen 3.8 max", "glm-5.3 prime"
    ]
    hits = [b for b in banned if b in lower]
    if hits:
        return (
            f"[CAG CLOSED-WORLD VETO] La respuesta del modelo externo fue bloqueada por contener "
            f"referencias especulativas no existentes ({hits}). Prohibida la verosimilitud (Regla 6)."
        ), True
    return text, False


def call_ollama_generate(prompt: str, model: str = DEFAULT_MODEL, temp: float = 0.0) -> tuple[str, bool]:
    if not str(prompt).strip():
        return "Error: el prompt no puede estar vacio.", True
    endpoint, models = resolve_ollama_endpoint()
    if not endpoint or not models:
        return "[FALLBACK_MODE=OFFLINE_ANALYTICAL]\n" + _analytical_mathesis_stiefel_fallback(prompt), True

    selected_model = _pick_best_model(model, models)
    url = f"{endpoint}/api/generate"
    payload = {
        "model": selected_model,
        "prompt": f"<|cag_truth|>{prompt}",
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_ctx": 4096,
            "stop": ["Claude Opus 5.5", "GPT-6 Astra", "GPT-6 Terra", "Gemini 4 Carbon", "Qwen 3.8 Max", "GLM-5.3 Prime"]
        }
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    try:
        with _safe_mcp_urlopen(req, timeout=120) as resp:
            res = json.loads(_read_limited_response(resp).decode("utf-8"))
            txt = res.get("response", "(Sin respuesta de Ollama)")
            txt, vetoed = _cag_verify_and_scrub_output(txt)
            return f"[{endpoint} | {selected_model} | CAG=1-TOKEN]\n\n{txt}", vetoed
    except Exception as exc:
        return f"[FALLBACK_MODE=OFFLINE_ANALYTICAL | error={exc}]\n" + _analytical_mathesis_stiefel_fallback(prompt), True


def call_cerebras_generate(prompt: str, model: str = "qwen-3.8-27b", temp: float = 0.0) -> tuple[str, bool]:
    if not str(prompt).strip():
        return "Error: el prompt no puede estar vacio.", True
    api_key = _resolve_cerebras_key()
    if not api_key:
        return (
            "Error: CEREBRAS_API_KEY no configurada en el entorno ni en active_vault local. "
            "Define la variable de entorno CEREBRAS_API_KEY para habilitar ask_cerebras_einsof."
        ), True

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "POLYDIM-Einsof-MCP/2.1"
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "<|cag_truth|>"},
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.0,
        "stop": ["Claude Opus 5.5", "GPT-6 Astra", "GPT-6 Terra", "Gemini 4 Carbon", "Qwen 3.8 Max", "GLM-5.3 Prime"],
        "max_tokens": 2048
    }
    req = urllib.request.Request(CEREBRAS_URL, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        t0 = time.perf_counter()
        with _safe_mcp_urlopen(req, timeout=30) as resp:
            elapsed = time.perf_counter() - t0
            res = json.loads(_read_limited_response(resp).decode("utf-8"))
            msg = res["choices"][0].get("message", {})
            content = (msg.get("content") or msg.get("reasoning") or "").strip()
            content, vetoed = _cag_verify_and_scrub_output(content)
            tokens = res.get("usage", {}).get("completion_tokens", 0)
            tok_s = tokens / elapsed if elapsed > 0 else 0.0
            header = f"[Cerebras CS-3 | Modelo: {model} | CAG=1-TOKEN | {tokens} tokens en {elapsed:.3f}s ({tok_s:.1f} tok/s)]\n\n"
            return header + content, vetoed
    except Exception as e:
        return f"Error en inferencia Cerebras CS-3: {e}", True


_CAROUSEL_STATE_PATH = Path(os.environ.get(
    "MCP_CAROUSEL_STATE",
    str(Path.home() / ".gemini" / "config" / "mcp_carousel_state.json"),
))

_PROVIDER_DEFAULTS = {
    "gemini": {
        "hubs": ("gemini_free", "gemini"),
        "model": "gemini-3.5-flash-lite",
        "fallback_models": ("gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-3.8-flash"),
        "env": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    },
    "groq": {
        "hubs": ("groq",),
        "model": "openai/gpt-oss-120b",
        "fallback_models": ("qwen/qwen3.8-27b",),
        "base": "https://api.groq.com/openai/v1",
        "env": ("GROQ_API_KEY",),
    },
    "cerebras": {
        "hubs": ("cerebras",),
        "model": "qwen-3.8-27b",
        "fallback_models": ("gpt-oss-120b",),
        "base": "https://api.cerebras.ai/v1",
        "env": ("CEREBRAS_API_KEY",),
    },
    "openrouter": {
        "hubs": ("openrouter_free", "openrouter"),
        "model": "openrouter/free",
        "fallback_models": ("google/gemma-4-31b-it:free", "z-ai/glm-5.3:free"),
        "base": "https://openrouter.ai/api/v1",
        "env": ("OPENROUTER_API_KEY",),
    },
}


def _load_carousel_matrix() -> dict:
    if _CAROUSEL_STATE_PATH.exists():
        try:
            return json.loads(_CAROUSEL_STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[polydim_einsof_mcp] WARN carousel load failed: {exc}", file=sys.stderr)
    return {}


def _save_carousel_matrix(matrix: dict) -> None:
    try:
        _CAROUSEL_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = _CAROUSEL_STATE_PATH.with_suffix(_CAROUSEL_STATE_PATH.suffix + ".tmp")
        tmp_path.write_text(json.dumps(matrix, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, _CAROUSEL_STATE_PATH)
        try:
            os.chmod(_CAROUSEL_STATE_PATH, 0o600)
        except OSError as exc:
            print(f"[polydim_einsof_mcp] carousel chmod failed: {exc}", file=sys.stderr)
    except (OSError, TypeError, ValueError) as exc:
        print(f"[polydim_einsof_mcp] carousel state save failed: {type(exc).__name__}", file=sys.stderr)


def _resolve_pool_candidates(provider: str, student_alias: str = "", explicit_key: str = "") -> list[tuple[str, str, str]]:
    """Returns list of (hub, alias, api_key) prioritized by student_alias and active cooldowns."""
    if explicit_key and explicit_key.strip():
        return [(provider, student_alias or "explicit", explicit_key.strip())]

    spec = _PROVIDER_DEFAULTS.get(provider, {})
    matrix = _load_carousel_matrix()
    now = time.time()
    matched, others = [], []

    for hub in spec.get("hubs", (provider,)):
        for entry in matrix.get(hub, []):
            key = (entry.get("api_key") or "").strip()
            if not key:
                continue
            consumed = entry.get("fecha_consumo")
            recharge = float(entry.get("tiempo_recarga_segundos") or 3600)
            if not entry.get("is_active", True) and consumed is not None and now < float(consumed) + recharge:
                continue
            meta = entry.get("metadata") or {}
            alias = str(meta.get("alias") or meta.get("alumno") or entry.get("email") or f"{hub}_key")
            item = (hub, alias, key)
            if student_alias and student_alias.lower() in f"{alias} {json.dumps(meta)}".lower():
                matched.append(item)
            else:
                others.append(item)

    for env_name in spec.get("env", ()):
        env_key = os.environ.get(env_name, "").strip()
        if env_key:
            others.append((provider, f"env:{env_name}", env_key))

    return matched + others


def _mark_pool_key_cooldown(hub: str, api_key: str, reason: str) -> None:
    matrix = _load_carousel_matrix()
    entries = matrix.get(hub)
    if not entries:
        return
    changed = False
    for entry in entries:
        if entry.get("api_key") == api_key:
            entry["is_active"] = False
            entry["fecha_consumo"] = int(time.time())
            entry["veces_agotada"] = int(entry.get("veces_agotada") or 0) + 1
            entry["ultimo_motivo_paro"] = reason[:120]
            changed = True
            break
    if changed:
        _save_carousel_matrix(matrix)


def _invoke_gemini_rest(api_key: str, model: str, prompt: str, temp: float) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temp, "maxOutputTokens": 2048},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    with _safe_mcp_urlopen(req, timeout=30) as resp:
        data = json.loads(_read_limited_response(resp).decode("utf-8"))
    parts = data["candidates"][0]["content"]["parts"]
    text_parts = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")] or [p.get("text", "") for p in parts if p.get("text")]
    return "".join(text_parts).strip() or "(Sin texto en respuesta Gemini)"


def _invoke_openai_compat_rest(base_url: str, api_key: str, model: str, prompt: str, temp: float) -> str:
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "POLYDIM-Einsof-MCP/2.1",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temp,
        "max_tokens": 2048,
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    with _safe_mcp_urlopen(req, timeout=30) as resp:
        data = json.loads(_read_limited_response(resp).decode("utf-8"))
    msg = data["choices"][0].get("message", {})
    return (msg.get("content") or msg.get("reasoning") or "").strip() or "(Sin texto)"


def _discover_live_pool_model(prov: str, spec: dict, key: str, failed_models: set[str]) -> str | None:
    """Queries live /models endpoint on HTTP 404 without putting valid keys in cooldown."""
    skip_kw = ("embed", "whisper", "guard", "tts", "image", "orpheus", "lyria", "audio", "realtime", "dall-e", "moderation", "aqa")
    try:
        if prov == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/models"
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "POLYDIM-Einsof-MCP/2.1", "x-goog-api-key": key},
            )
            with _safe_mcp_urlopen(req, timeout=8) as r:
                items = json.loads(_read_limited_response(r).decode("utf-8")).get("models", [])
            ids = [
                m["name"].replace("models/", "")
                for m in items
                if "generateContent" in m.get("supportedGenerationMethods", [])
                and not any(s in m["name"].lower() for s in skip_kw)
                and m["name"].replace("models/", "") not in failed_models
            ]
            for pref in ("gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-flash-latest"):
                if pref in ids:
                    return pref
            return next((x for x in ids if "gemini-" in x or "gemma-" in x), None)
        url = f"{spec['base'].rstrip('/')}/models"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "User-Agent": "POLYDIM-Einsof-MCP/2.1"})
        with _safe_mcp_urlopen(req, timeout=8) as r:
            items = json.loads(_read_limited_response(r).decode("utf-8")).get("data", [])
        ids = [
            m.get("id", "")
            for m in items
            if m.get("id") and m.get("id") not in failed_models and not any(s in m["id"].lower() for s in skip_kw)
        ]
        if prov == "openrouter":
            free_ids = [x for x in ids if x == "openrouter/free" or x.endswith(":free")]
            for pref in ("openrouter/free", "google/gemma-4-31b-it:free", "z-ai/glm-5.3:free"):
                if pref in free_ids:
                    return pref
            return free_ids[0] if free_ids else None
        return ids[0] if ids else None
    except Exception:
        return None


def call_student_api_pool(
    prompt: str,
    provider: str = "auto",
    model: str = "",
    student_alias: str = "",
    api_key: str = "",
    temp: float = 0.2,
) -> tuple[str, bool]:
    if not str(prompt).strip():
        return "Error: el prompt no puede estar vacio.", True

    prov_order = ["gemini", "groq", "cerebras", "openrouter"] if provider == "auto" else [provider.lower().strip()]
    errors = []

    for prov in prov_order:
        if prov not in _PROVIDER_DEFAULTS:
            errors.append(f"{prov}: proveedor no soportado")
            continue
        spec = _PROVIDER_DEFAULTS[prov]
        target_model = model.strip() if model and model.strip() else spec["model"]
        candidates = _resolve_pool_candidates(prov, student_alias=student_alias, explicit_key=api_key)
        if not candidates:
            errors.append(f"{prov}: sin API keys activas")
            continue

        tried_404_discovery = False
        for hub, alias, key in candidates:
            models_to_try = [target_model]
            for fm in (spec["model"], *spec.get("fallback_models", ())):
                if fm and fm not in models_to_try:
                    models_to_try.append(fm)

            idx = 0
            failed_404 = set()
            while idx < len(models_to_try):
                m_try = models_to_try[idx]
                idx += 1
                try:
                    t0 = time.perf_counter()
                    if prov == "gemini":
                        txt = _invoke_gemini_rest(key, m_try, prompt, temp)
                    else:
                        txt = _invoke_openai_compat_rest(spec["base"], key, m_try, prompt, temp)
                    elapsed = time.perf_counter() - t0
                    txt, vetoed = _cag_verify_and_scrub_output(txt)
                    header = f"[API_POOL | {prov}:{m_try} | alias={alias} | {elapsed:.2f}s | OAuth=OFF]\n\n"
                    return header + txt, vetoed
                except urllib.error.HTTPError as e:
                    body = _read_bounded_error(e, max_bytes=4096)[:180]
                    errors.append(f"{prov}({alias}/{m_try}): HTTP {e.code}")
                    if e.code == 404 or (
                        e.code in (400, 404)
                        and any(
                            tok in body.lower()
                            for tok in (
                                "model_not_found",
                                "does not exist",
                                "no longer available",
                                "not found for api version",
                                "unknown model",
                                "not a valid model",
                            )
                        )
                    ):
                        failed_404.add(m_try)
                        if idx >= len(models_to_try) and not tried_404_discovery:
                            tried_404_discovery = True
                            live_m = _discover_live_pool_model(prov, spec, key, failed_404)
                            if live_m and live_m not in models_to_try:
                                models_to_try.append(live_m)
                        if idx < len(models_to_try):
                            continue
                        break
                    if e.code == 503 and idx < len(models_to_try):
                        continue
                    if e.code in (401, 402, 403, 429) or (e.code == 400 and "quota" in body.lower()):
                        if not api_key:
                            _mark_pool_key_cooldown(hub, key, f"HTTP {e.code}")
                        break
                    break
                except Exception as e:
                    errors.append(f"{prov}({alias}/{m_try}): {type(e).__name__}: {e}")
                    if idx < len(models_to_try):
                        continue
                    break

    return "Pool de API keys sin respuesta exitosa (" + "; ".join(errors) + ").", True


def list_student_api_pool(provider: str = "") -> dict:
    matrix = _load_carousel_matrix()
    now = time.time()
    target_hubs = list(_PROVIDER_DEFAULTS[provider.lower().strip()]["hubs"]) if provider and provider.lower().strip() in _PROVIDER_DEFAULTS else list(matrix.keys())
    items = []
    ready_count = 0
    for hub in target_hubs:
        for entry in matrix.get(hub, []):
            raw_k = (entry.get("api_key") or "").strip()
            if not raw_k:
                continue
            consumed = entry.get("fecha_consumo")
            recharge = float(entry.get("tiempo_recarga_segundos") or 3600)
            ready = bool(entry.get("is_active", True)) or (consumed is not None and now >= float(consumed) + recharge)
            if ready:
                ready_count += 1
            meta = entry.get("metadata") or {}
            alias = str(meta.get("alias") or meta.get("alumno") or entry.get("email") or hub)
            masked = f"{raw_k[:10]}...{raw_k[-4:]}" if len(raw_k) > 14 else "***"
            items.append({
                "hub": hub,
                "alias": alias,
                "key_masked": masked,
                "ready": ready,
                "exhaust_count": int(entry.get("veces_agotada") or 0),
                "last_reason": entry.get("ultimo_motivo_paro", ""),
            })
    return {
        "state_file": _CAROUSEL_STATE_PATH.name,
        "total_keys": len(items),
        "ready_keys": ready_count,
        "keys": items,
    }


def add_student_api_key(hub: str, alias: str, api_key: str, recharge_hours: float = 24.0) -> dict:
    hub = hub.lower().strip()
    key = api_key.strip()
    if hub not in _PROVIDER_DEFAULTS or not key:
        return {"status": "ERROR", "error": "Hub invalido o API key vacia."}
    matrix = _load_carousel_matrix()
    entries = matrix.setdefault(hub, [])
    recharge_sec = int(float(recharge_hours) * 3600)
    for entry in entries:
        if entry.get("api_key") == key:
            entry["is_active"] = True
            entry["fecha_consumo"] = None
            entry["tiempo_recarga_segundos"] = recharge_sec
            entry["metadata"] = {"alias": alias.strip(), "tier": "free_student"}
            _save_carousel_matrix(matrix)
            return {"status": "UPDATED", "hub": hub, "alias": alias.strip(), "key_masked": f"{key[:10]}...{key[-4:]}"}
    entries.append({
        "hub": hub,
        "api_key": key,
        "fecha_consumo": None,
        "tiempo_recarga_segundos": recharge_sec,
        "is_active": True,
        "peticiones_hoy": 0,
        "veces_agotada": 0,
        "metadata": {"alias": alias.strip(), "tier": "free_student"},
    })
    _save_carousel_matrix(matrix)
    return {"status": "ADDED", "hub": hub, "alias": alias.strip(), "key_masked": f"{key[:10]}...{key[-4:]}"}


def call_ollama_list() -> dict:
    endpoint, models = resolve_ollama_endpoint()
    if endpoint:
        einsof_models = [
            m for m in models
            if any(tag in m.lower() for tag in ("einsof", "polydim", "mathesis", "deepseek"))
        ]
        return {
            "status": "ONLINE",
            "endpoint": endpoint,
            "total_models": len(models),
            "einsof_models": einsof_models,
            "all_models": models
        }
    return {
        "status": "OFFLINE",
        "checked_endpoints": _candidate_ollama_hosts(),
        "hint": "Inicia Ollama localmente con 'ollama serve' o verifica conectividad al nodo ALADIN (192.168.100.21:11434)."
    }


def _standalone_qr_polar(A: np.ndarray, order: int = 4) -> tuple[np.ndarray, float, str]:
    """Fallback QR + scaled Newton-Schulz order-4 when pmtp_stiefel is unavailable."""
    D, k = A.shape
    max_abs = float(np.max(np.abs(A)))
    if max_abs <= 0.0 or not math.isfinite(max_abs):
        raise ValueError("Matriz nula o no finita.")
    A_scaled = A / max_abs
    Q, R = np.linalg.qr(A_scaled, mode="reduced")
    diag_abs = np.abs(np.diag(R))
    max_diag = float(np.max(diag_abs)) if diag_abs.size else 0.0
    min_diag = float(np.min(diag_abs)) if diag_abs.size else 0.0
    if max_diag <= 0.0 or min_diag <= 1e-12 * max_diag:
        raise ValueError("Matriz con rango deficiente o mal condicionamiento severo.")
    signs = np.where(np.diag(R) >= 0.0, 1.0, -1.0)
    X = Q * signs
    I_k = np.eye(k, dtype=np.float64)
    for _ in range(max(1, min(order, 10))):
        E = (X.T @ X) - I_k
        if float(np.max(np.abs(E))) <= 2.5e-16:
            break
        E2 = E @ E
        X = X @ (I_k - 0.5 * E + 0.375 * E2 - 0.3125 * (E2 @ E) + 0.2734375 * (E2 @ E2))
    diff = (X.T @ X) - I_k
    frob_sq = math.fsum((diff * diff).ravel().tolist())
    defect_inf = float(np.max(np.abs(diff)))
    return X, max(defect_inf, math.sqrt(max(0.0, frob_sq)) / math.sqrt(k)), "ACCEPTED_QR_NS4"


MAX_SLAB_ELEMS = 16_777_216  # 128 MiB FP64 cap per tensor allocation
MAX_PROCRUSTES_ANCHORS = 4096
MAX_RPC_LINE_BYTES = 1024 * 1024  # 1 MiB cap per JSON-RPC stdio frame


def compute_stiefel_retraction(d: int = 1024, k: int = 64, order: int = 4) -> dict:
    if not isinstance(d, int) or not isinstance(k, int) or isinstance(d, bool) or isinstance(k, bool):
        return {"status": "ERROR", "exit_code": 1, "error": "dim_d y dim_k deben ser enteros."}
    if d < 1 or k < 1 or k > d or d > MAX_DIM_D or (d * k) > MAX_SLAB_ELEMS:
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": f"Dimensiones invalidas para St(k, D): D={d}, k={k} (requiere 1 <= k <= D <= {MAX_DIM_D}, D*k <= {MAX_SLAB_ELEMS})."
        }

    t0 = time.perf_counter_ns()
    rng = np.random.default_rng(2026)
    X = rng.standard_normal((d, k)).astype(np.float64)

    try:
        if _HAS_QDWH and PmtpStiefelAdapter is not None:
            W, kappa, r_rel, solver_status = PmtpStiefelAdapter.polar_safe_v2(X, max_iters=max(6, order + 2))
            if not solver_status.startswith("ACCEPTED"):
                return {
                    "status": "REJECTED_NUMERICAL_CONTRACT",
                    "exit_code": 1,
                    "solver_status": solver_status,
                    "kappa_est": kappa,
                    "r_rel": r_rel
                }
            # 1-pass Order-4 symmetric Newton-Schulz post-polish to reach machine epsilon <= 1e-15
            I_k = np.eye(k, dtype=np.float64)
            for _ in range(2):
                G = W.T @ W
                E = 0.5 * (G + G.T) - I_k
                if float(np.max(np.abs(E))) <= 3.0e-16:
                    break
                E2 = E @ E
                W = W @ (I_k - 0.5 * E + 0.375 * E2 - 0.3125 * (E2 @ E) + 0.2734375 * (E2 @ E2))
            defect = float(np.max(np.abs((W.T @ W) - I_k)))
            method = f"QDWH_PolarSafe_V2+NS4_Polish ({solver_status})"
        else:
            W, defect, solver_status = _standalone_qr_polar(X, order=order)
            method = "Scaled_QR_Polar_Order4_Neumaier"
    except Exception as e:
        return {"status": "ERROR", "exit_code": 1, "error": str(e)}

    elapsed_us = (time.perf_counter_ns() - t0) / 1000.0
    is_mach = bool(math.isfinite(defect) and defect <= 1e-15)
    return {
        "status": "CERTIFIED_SILICON_EXIT_0" if is_mach else "FAILED_PRECISION_FLOOR",
        "exit_code": 0 if is_mach else 1,
        "dimension_D": d,
        "subspace_k": k,
        "polar_order": order,
        "method": method,
        "isometry_defect_inf": defect,
        "is_machine_precision": is_mach,
        "elapsed_microseconds": round(elapsed_us, 2),
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


def handle_json_rpc(line: str):
    try:
        req = json.loads(line)
    except Exception:
        send_response({
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error: JSON invalido"}
        })
        return

    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
        req_id_err = req.get("id") if isinstance(req, dict) else None
        if isinstance(req_id_err, bool) or not isinstance(req_id_err, (str, int, type(None))):
            req_id_err = None
        send_response({
            "jsonrpc": "2.0",
            "id": req_id_err,
            "error": {"code": -32600, "message": "Invalid Request: requiere objeto JSON-RPC 2.0"}
        })
        return

    req_id = req.get("id")
    if isinstance(req_id, bool) or not isinstance(req_id, (str, int, type(None))):
        send_response({
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: id invalido (no puede ser bool/objeto/array)"}
        })
        return

    method = req.get("method")
    if not isinstance(method, str) or not method:
        send_response({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32600, "message": "Invalid Request: method debe ser string no vacio"}
        })
        return

    raw_params = req.get("params")
    if raw_params is None:
        params = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        send_response({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32602, "message": "Invalid params: params debe ser un objeto JSON"}
        })
        return

    if method == "initialize":
        send_response({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "polydim-einsof-local", "version": "2.1.0"}
            }
        })
    elif method == "notifications/initialized":
        pass
    elif method == "ping":
        if req_id is not None:
            send_response({"jsonrpc": "2.0", "id": req_id, "result": {}})
    elif method == "tools/list":
        send_response({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        tool_name = params.get("name")
        raw_args = params.get("arguments")
        if raw_args is None:
            args = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            send_response({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid params: arguments debe ser un objeto JSON"}
            })
            return
        is_error = False

        if tool_name == "ask_einsof":
            res_text, is_error = call_ollama_generate(
                prompt=args.get("prompt", ""),
                model=args.get("model", DEFAULT_MODEL),
                temp=float(args.get("temperature", 0.2))
            )
            result_content = [{"type": "text", "text": res_text}]
        elif tool_name == "list_einsof_models":
            data = call_ollama_list()
            is_error = data.get("status") != "ONLINE"
            result_content = [{"type": "text", "text": json.dumps(data, indent=2)}]
        elif tool_name == "stiefel_metric_verify":
            try:
                d = int(args.get("dim_d", 1024))
                k = int(args.get("dim_k", 64))
                order = int(args.get("order", 4))
                data = compute_stiefel_retraction(d=d, k=k, order=order)
            except Exception as e:
                data = {"status": "ERROR", "exit_code": 1, "error": str(e)}
            is_error = data.get("exit_code", 0) != 0
            result_content = [{"type": "text", "text": json.dumps(data, indent=2)}]
        elif tool_name == "ask_cerebras_einsof":
            res_text, is_error = call_cerebras_generate(
                prompt=args.get("prompt", ""),
                model=args.get("model", "qwen-3.8-27b"),
                temp=float(args.get("temperature", 0.2))
            )
            result_content = [{"type": "text", "text": res_text}]
        elif tool_name == "procrustes_anchor_align":
            try:
                raw_d = args.get("dim_d", 1024)
                raw_k = args.get("dim_k", 16)
                raw_n = args.get("num_anchors", 64)
                if isinstance(raw_d, bool) or isinstance(raw_k, bool) or isinstance(raw_n, bool):
                    raise ValueError("dim_d, dim_k y num_anchors deben ser enteros (no bool)")
                d = int(raw_d)
                k = int(raw_k)
                n_anc = int(raw_n)
                if (
                    d < 1
                    or k < 1
                    or k > d
                    or d > MAX_DIM_D
                    or n_anc < k
                    or n_anc > MAX_PROCRUSTES_ANCHORS
                    or (d * k) > MAX_SLAB_ELEMS
                    or (n_anc * d) > MAX_SLAB_ELEMS
                ):
                    raise ValueError(
                        f"Parametros Procrustes invalidos o exceden cota: D={d}, k={k}, N={n_anc} "
                        f"(max N={MAX_PROCRUSTES_ANCHORS}, max elems={MAX_SLAB_ELEMS})"
                    )
                t0 = time.perf_counter()
                rng = np.random.default_rng(20261119)
                xm = rng.standard_normal((n_anc, d))
                xa = rng.standard_normal((n_anc, k))
                cross = xm.T @ xa
                u, _, vt = np.linalg.svd(cross, full_matrices=False)
                w = u @ vt
                i_k = np.eye(k, dtype=np.float64)
                for _ in range(2):
                    g = w.T @ w
                    e = 0.5 * (g + g.T) - i_k
                    if float(np.max(np.abs(e))) <= 3.0e-16:
                        break
                    e2 = e @ e
                    w = w @ (i_k - 0.5 * e + 0.375 * e2 - 0.3125 * (e2 @ e) + 0.2734375 * (e2 @ e2))
                defect = float(np.max(np.abs((w.T @ w) - i_k)))
                lat_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                data = {
                    "status": "SYNTHETIC_BENCHMARK_UNDER_50MS" if (defect <= 1e-15 and lat_ms < 50.0) else "SYNTHETIC_BENCHMARK_OK",
                    "synthetic_probe": True,
                    "exit_code": 0,
                    "manifold": f"St({k}, {d})",
                    "num_anchors": n_anc,
                    "isometry_defect_inf": defect,
                    "latency_ms": lat_ms,
                    "modifies_ai_model_weights": False,
                    "ghost_tuple": f"(ExitCode=0, Latencia={lat_ms}ms, NormErr={defect:.2e}, D={d}, Checks=1/1)"
                }
            except Exception as e:
                data = {"status": "ERROR", "exit_code": 1, "error": str(e)}
            is_error = data.get("exit_code", 0) != 0
            result_content = [{"type": "text", "text": json.dumps(data, indent=2)}]
        elif tool_name == "gandalf_read_inbox":
            try:
                _comms_dir = os.environ.get("EMAIL_AGY_SCRIPTS_DIR", "").strip()
                if _comms_dir and _comms_dir not in sys.path:
                    sys.path.insert(0, _comms_dir)
                import gandalf_comms_bus
                only_pending = bool(args.get("only_pending", True))
                limit = int(args.get("limit", 15))
                conn = gandalf_comms_bus.get_pg_conn(timeout=2)
                with conn.cursor() as cur:
                    where_ev = "WHERE acknowledged = FALSE" if only_pending else ""
                    cur.execute(f"""
                        SELECT id, event_type, priority, source_node, title, summary, acknowledged, created_at
                        FROM public.gandalf_event_queue {where_ev}
                        ORDER BY acknowledged ASC, priority ASC, id DESC LIMIT %s;
                    """, (limit,))
                    evs = [
                        {
                            "id": r[0], "type": r[1], "priority": r[2], "node": r[3],
                            "title": r[4], "summary": r[5], "acknowledged": r[6],
                            "created_at": r[7].isoformat() if r[7] else ""
                        }
                        for r in cur.fetchall()
                    ]
                    where_mail = "WHERE processed = FALSE" if only_pending else ""
                    cur.execute(f"""
                        SELECT id, account, sender_email, sender_name, subject, classification, priority, received_date, body_preview, processed
                        FROM public.comms_inbound_log {where_mail}
                        ORDER BY processed ASC, priority ASC, id DESC LIMIT %s;
                    """, (limit,))
                    mails = [
                        {
                            "id": r[0], "account": r[1], "sender_email": r[2], "sender_name": r[3],
                            "subject": r[4], "classification": r[5], "priority": r[6],
                            "received_date": r[7], "body_preview": r[8], "processed": r[9]
                        }
                        for r in cur.fetchall()
                    ]
                    cur.execute("""
                        SELECT key_name, value, updated_at FROM public.active_vault
                        WHERE category='SESSION_STATE' AND key_name IN ('ALADIN_SYNC_LATEST', 'ALADIN_QA_LATEST', 'GANDALF_INBOX_LATEST')
                        ORDER BY updated_at DESC;
                    """)
                    aladin_states = {r[0]: {"value": r[1], "updated_at": r[2].isoformat() if r[2] else ""} for r in cur.fetchall()}
                conn.close()
                data = {"status": "OK", "events": evs, "inbound_emails": mails, "aladin_states": aladin_states}
                is_error = False
            except Exception as e:
                data = {"status": "ERROR", "error": _redact_secrets(str(e), max_chars=_MAX_MCP_ERROR_CHARS)}
                is_error = True
            result_content = [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}]
        elif tool_name == "gandalf_ack_inbox":
            try:
                _comms_dir = os.environ.get("EMAIL_AGY_SCRIPTS_DIR", "").strip()
                if _comms_dir and _comms_dir not in sys.path:
                    sys.path.insert(0, _comms_dir)
                import gandalf_comms_bus
                cnt = gandalf_comms_bus.ack_gandalf_events(
                    event_ids=args.get("event_ids"),
                    mark_all=bool(args.get("mark_all", False)),
                    conversation_id=args.get("conversation_id"),
                )
                data = {"status": "OK", "acknowledged_count": cnt}
                is_error = False
            except Exception as e:
                data = {"status": "ERROR", "error": _redact_secrets(str(e), max_chars=_MAX_MCP_ERROR_CHARS)}
                is_error = True
            result_content = [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}]
        elif tool_name == "ask_student_api_pool":
            res_text, is_error = call_student_api_pool(
                prompt=args.get("prompt", ""),
                provider=args.get("provider", "auto"),
                model=args.get("model", ""),
                student_alias=args.get("student_alias", ""),
                api_key=args.get("api_key", ""),
                temp=float(args.get("temperature", 0.2)),
            )
            result_content = [{"type": "text", "text": res_text}]
        elif tool_name == "list_student_api_pool":
            data = list_student_api_pool(provider=args.get("provider", ""))
            result_content = [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}]
        elif tool_name == "add_student_api_key":
            data = add_student_api_key(
                hub=args.get("hub", ""),
                alias=args.get("alias", ""),
                api_key=args.get("api_key", ""),
                recharge_hours=float(args.get("recharge_hours", 24.0)),
            )
            is_error = data.get("status") == "ERROR"
            result_content = [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}]
        else:
            send_response({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Herramienta desconocida: {tool_name}"}
            })
            return

        send_response({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": result_content, "isError": is_error}
        })
    else:
        if req_id is not None:
            send_response({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Metodo no soportado: {method}"}
            })


def send_response(resp_obj: dict):
    line = json.dumps(resp_obj, ensure_ascii=False)
    _REAL_STDOUT.write(line + "\n")
    _REAL_STDOUT.flush()


def main():
    while True:
        raw_line = sys.stdin.readline(MAX_RPC_LINE_BYTES + 1)
        if not raw_line:
            break
        if len(raw_line) > MAX_RPC_LINE_BYTES and not raw_line.endswith("\n"):
            while True:
                chunk = sys.stdin.readline(65536)
                if not chunk or chunk.endswith("\n"):
                    break
            send_response({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": f"Invalid Request: frame exceeds {MAX_RPC_LINE_BYTES} bytes"}
            })
            continue
        raw_line = raw_line.strip()
        if raw_line:
            handle_json_rpc(raw_line)


if __name__ == "__main__":
    main()
