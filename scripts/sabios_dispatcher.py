# -*- coding: utf-8 -*-
"""
Despachador Dinamico del Tribunal de Sabios — POLYDIM-EINSOF (v2.2 SOTA + Helena)
=================================================================================
Ejecucion real y verificada en silicio / APIs vivas sin simulaciones (Regla 1 / Ariel's Law).
Politica de Despacho:
  - Por defecto (allow_paid=False): restringe el despacho a ALADIN/Ollama local +
    Free-Tier Pools ($0 USD).
  - Con --allow-paid: habilita explícitamente el roster completo (SOTA Token Plan / APIs activas del vault).
  - Envolvente Helena (Regla 3 / 3.1): Todo payload tensorial externo se envuelve con
    encode_4bit_quant_carrier / encode_png_carrier de helena_carrier_bridge.py.
"""
try:  # [API_USAGE_LEDGER] registro real de uso de API keys -> PG16 api_usage_ledger
    import os as _l_os
    import sys as _l_sys
    from pathlib import Path as _l_Path

    _l_here = _l_Path(__file__).resolve()
    _l_candidates = [
        _l_os.environ.get("POLYDIM_SCRIPTS_DIR"),
        str(_l_here.parent),
        str(_l_here.parents[2] / "POLYDIM_EINSOF" / "scripts") if len(_l_here.parents) > 2 else "",
    ]
    for _l_dir in _l_candidates:
        if _l_dir and (_l_Path(_l_dir) / "api_usage_ledger.py").exists():
            if _l_dir not in _l_sys.path:
                _l_sys.path.insert(0, _l_dir)
            break
    import api_usage_ledger as _l_ledger
    _l_ledger.install(caller="sabios_dispatcher.py")
except Exception:
    pass
import argparse
import asyncio
import base64
import hashlib
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

try:
    import psycopg2
except ImportError:
    psycopg2 = None

_THIS_DIR = Path(__file__).resolve().parent
_HELENA_CANDIDATES = [
    _THIS_DIR,
    _THIS_DIR / "client_kit",
    _THIS_DIR.parent / "qlora_2027_core" / "core",
    Path(r"e:\Polydim_2027_core\Qlora\core"),
]
_HELENA_CORE_DIR = next(
    (c for c in _HELENA_CANDIDATES if (c / "helena_carrier_bridge.py").exists()),
    _THIS_DIR,
)
if str(_HELENA_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_HELENA_CORE_DIR))

from helena_carrier_bridge import encode_4bit_quant_carrier, encode_png_carrier

PG_HOST = os.environ.get("PGHOST", "localhost")
PG_PORT = int(os.environ.get("PGPORT", 5432))
PG_USER = os.environ.get("PGUSER", "postgres")
PG_DB = os.environ.get("PGDATABASE", "polydim_active_db")


def _resolve_gandalf_vault_dir() -> Path:
    candidates = [
        os.environ.get("GANDALF_VAULT_DIR"),
        r"C:\Users\eluithi\.gandalf_vault",
        str(Path.home() / ".gandalf_vault"),
        "/home/agt/.gandalf_vault",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return Path(c)
    return Path.home() / ".gandalf_vault"


GANDALF_VAULT_DIR = _resolve_gandalf_vault_dir()
CAROUSEL_STATE_FILE = Path(
    os.environ.get("MCP_CAROUSEL_STATE_PATH")
    or (Path.home() / ".gemini" / "config" / "mcp_carousel_state.json")
)
if not CAROUSEL_STATE_FILE.exists() and (GANDALF_VAULT_DIR / "carousel_keys.json").exists():
    CAROUSEL_STATE_FILE = GANDALF_VAULT_DIR / "carousel_keys.json"
GANDALF_ENV_FILE = GANDALF_VAULT_DIR / "keys.env"
DEFAULT_BAILIAN_BASE = "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"
OLLAMA_CANDIDATES = ("http://127.0.0.1:11434", "http://192.168.100.21:11434")

PROVIDER_KEY_POOLS = {
    # Free-Tier ($0 USD)
    "groq": [f"Groq_Pool_{i:02d}" for i in range(1, 11)] + [f"Groq_Pool{i}" for i in range(1, 8)],
    "sambanova": [f"SambaNova_Pool_{i:02d}" for i in range(1, 11)],
    "gemini_free": [],  # Deshabilitado 2026-12-30 (api_tos_circuit_breaker_and_cdp_guard.md §1: sin rotación multi-proyecto free-tier)
    "openrouter_free": ["openrouter_api_key", "OpenRouter_Ariel_Master", "OpenRouter"],
    # Paid SOTA (Bloqueadas salvo --paid)
    "bailian": ["ALIBABA_TOKEN_PLAN_ESSENTIAL", "Alibaba_Bailian_Pro", "alibaba_bailian_pro_key", "Alibaba_Bailian_Flash"],
    "kimi": ["Kimi_Moonshot_Paid_MS", "kimi_api_key", "Kimi_Moonshot_Pool1", "Kimi_Moonshot_Pool2"],
    "kimi_paid": ["Kimi_Moonshot_Paid_MS"],
    "claude": ["Claude_Pool2", "Claude_Pool3", "Claude_Pool5", "Claude_Pool6", "Claude_Pool7"],
    "gemini": ["Gemini_AIStudio_agt1973_BILLED"],
    "gemini_paid": ["Gemini_AIStudio_agt1973_BILLED"],
    "zhipu_paid": ["Zhipu_Zai_Paid"],
    "openai": ["OpenAI_Direct_Paid_30USD", "openai_api_key"],
    "openrouter": ["openrouter_api_key", "OpenRouter_Ariel_Master", "OpenRouter"],
    "cerebras": ["cerebras_api_key", "Cerebras_HighSpeed"],
    "deepseek": ["deepseek_api_key", "DeepSeek"],
    "perplexity": ["Perplexity_Paga", "perplexity_api_key"],
}


def get_db_connection():
    if psycopg2 is None:
        raise RuntimeError("psycopg2 no instalado en este nodo")
    kwargs = {"dbname": PG_DB, "host": PG_HOST, "port": PG_PORT, "user": PG_USER, "connect_timeout": 3}
    env_pwd = os.environ.get("PGPASSWORD")
    if env_pwd:
        kwargs["password"] = env_pwd
    try:
        return psycopg2.connect(**kwargs)
    except Exception as exc:
        raise RuntimeError(f"No se pudo conectar a PostgreSQL {PG_DB} (configure PGPASSWORD o .pgpass): {exc}") from exc
    raise RuntimeError("No se pudo conectar a PostgreSQL polydim_active_db")


def load_vault_secrets():
    """Carga claves y endpoints desde active_vault (si disponible) y .gandalf_vault sin exponerlos."""
    wanted = {k for pool in PROVIDER_KEY_POOLS.values() for k in pool}
    wanted.add("Alibaba_Bailian_Endpoint")
    rows = []
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT key_name, value FROM active_vault WHERE key_name = ANY(%s);",
            (list(wanted),),
        )
        rows = cur.fetchall()
        conn.close()
    except Exception:
        rows = []

    vault = {}
    token_plan_base = None
    for kname, raw in rows:
        val = str(raw).strip()
        if val.startswith('"') and val.endswith('"'):
            val = val[1:-1]
        if not val or "TIER" in val.upper() or "BLOCKED" in val.upper():
            continue
        if val.startswith("{") and val.endswith("}"):
            try:
                jval = json.loads(val)
                if "BLOCKED" in str(jval.get("status", "")).upper():
                    continue
                if "api_key" in jval:
                    val = str(jval["api_key"]).strip()
                    if jval.get("base_url"):
                        token_plan_base = str(jval["base_url"]).rstrip("/")
                elif "endpoint" in jval or "base_url" in jval:
                    val = str(jval.get("endpoint") or jval.get("base_url")).strip()
                else:
                    continue
            except Exception:
                continue
        vault.setdefault(kname, val)

    ep = vault.get("Alibaba_Bailian_Endpoint", "").rstrip("/")
    if token_plan_base:
        bailian_base = token_plan_base
    elif ep and ep.startswith("http"):
        bailian_base = f"{ep}/compatible-mode/v1" if not ep.endswith("/v1") else ep
    else:
        bailian_base = DEFAULT_BAILIAN_BASE

    # Cargar claves desde carpeta segura .gandalf_vault/keys.env (sin Git, solo local)
    if GANDALF_ENV_FILE.exists():
        env_map = {
            "GROQ_API_KEY": "Groq_Pool_01",
            "SAMBANOVA_API_KEY": "SambaNova_Pool_01",
            "GEMINI_API_KEY": "Gemini_AIStudio_agt1973_BILLED",
            "ZHIPU_API_KEY": "Zhipu_Zai_Paid",
            "ZAI_API_KEY": "Zhipu_Zai_Paid",
            "OPENAI_API_KEY": "OpenAI_Direct_Paid_30USD",
            "OPENROUTER_API_KEY": "openrouter_api_key",
            "KIMI_API_KEY": "kimi_api_key",
            "KIMI_PAID_MS_API_KEY": "Kimi_Moonshot_Paid_MS",
            "MOONSHOT_API_KEY": "Kimi_Moonshot_Pool1",
            "ANTHROPIC_API_KEY": "Claude_Pool2",
            "CEREBRAS_API_KEY": "cerebras_api_key",
            "DEEPSEEK_API_KEY": "deepseek_api_key",
            "BAILIAN_TOKEN_PLAN_KEY": "ALIBABA_TOKEN_PLAN_ESSENTIAL",
            "DASHSCOPE_API_KEY": "Alibaba_Bailian_Pro",
            "PERPLEXITY_API_KEY": "Perplexity_Paga",
        }
        try:
            for ln in GANDALF_ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
                ln = ln.strip()
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                ek, ev = ln.split("=", 1)
                ek, ev = ek.strip(), ev.strip().strip('"').strip("'")
                if ek == "DASHSCOPE_BASE_URL" and ev.startswith("http"):
                    bailian_base = ev.rstrip("/")
                elif ek in env_map and ev:
                    vault.setdefault(env_map[ek], ev)
        except Exception:
            pass

    return vault, bailian_base


def _load_carousel_cooldowns():
    if not CAROUSEL_STATE_FILE.exists():
        return {}
    try:
        return json.loads(CAROUSEL_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


PERMANENT_QUARANTINE_SECONDS = 315360000  # 10 anos: fail-closed ante HTTP 401/403 hasta revision humana


def _quarantine_key_pg16(hub, key_alias, key_value, http_code, err_body=""):
    """Circuit breaker fail-closed (HTTP 401/403): mueve la key a api_keys_quarantined sin exponer secretos."""
    if not key_value:
        return False
    key_clean = str(key_value).strip()
    key_fp = "fp:" + hashlib.sha256(key_clean.encode("utf-8")).hexdigest()[:12]
    key_tail = (".." + key_clean[-4:]) if len(key_clean) >= 4 else ""
    node = socket.gethostname() or "unknown"
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        conn = get_db_connection()
        if conn is None:
            return False
        try:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE active_vault
                SET category = 'api_keys_quarantined', updated_at = NOW()
                WHERE category = 'api_keys'
                  AND trim(value) = %s
                  AND NOT EXISTS (
                      SELECT 1 FROM active_vault v2
                      WHERE v2.category = 'api_keys_quarantined' AND v2.key_name = active_vault.key_name
                  )
                RETURNING key_name
                """,
                (key_clean,),
            )
            moved = [r[0] for r in cur.fetchall()]
            cur.execute(
                "SELECT value FROM active_vault WHERE category = 'reference_data' AND key_name = 'API_CIRCUIT_BREAKER_QUARANTINE_LOG'"
            )
            row = cur.fetchone()
            events = []
            if row and row[0]:
                try:
                    loaded = json.loads(row[0])
                    if isinstance(loaded, list):
                        events = loaded
                except Exception:
                    events = []
            events.append({
                "ts_utc": now_iso,
                "node": node,
                "hub": hub,
                "key_alias": str(key_alias),
                "key_fp": key_fp,
                "key_tail": key_tail,
                "http_code": int(http_code),
                "moved_vault_names": moved,
                "reason": str(err_body or f"HTTP {http_code}")[:120],
            })
            events = events[-200:]
            cur.execute(
                """
                INSERT INTO active_vault (category, key_name, value, updated_at)
                VALUES ('reference_data', 'API_CIRCUIT_BREAKER_QUARANTINE_LOG', %s, NOW())
                ON CONFLICT (category, key_name) DO UPDATE
                SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (json.dumps(events, ensure_ascii=False),),
            )
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception:
        return False


def _mark_carousel_cooldown(hub, key_value, reason, permanent=False, cooldown_seconds=None):
    try:
        data = _load_carousel_cooldowns()
        now = int(time.time())
        carousel_hub = hub[:-5] if hub.endswith("_free") else hub
        target_hubs = [hub] if hub == carousel_hub else [hub, carousel_hub]
        updated = False
        for th in target_hubs:
            entries = data.get(th, [])
            for entry in entries:
                if entry.get("api_key") == key_value:
                    entry["fecha_consumo"] = now
                    entry["is_active"] = False
                    entry["ultimo_motivo_paro"] = reason[:120]
                    entry["veces_agotada"] = entry.get("veces_agotada", 0) + 1
                    if permanent:
                        entry["tiempo_recarga_segundos"] = PERMANENT_QUARANTINE_SECONDS
                        entry["quarantined_permanent"] = True
                    elif cooldown_seconds is not None:
                        prev_cd = int(entry.get("tiempo_recarga_segundos") or 0)
                        entry["tiempo_recarga_segundos"] = max(prev_cd, int(cooldown_seconds))
                    updated = True
                    break
        if updated:
            CAROUSEL_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            CAROUSEL_STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def resolve_candidate_keys(hub, vault):
    """Devuelve lista ordenada de claves no enfriadas para el hub (excluye permanentemente cuarentenadas 401/403)."""
    carousel_all = _load_carousel_cooldowns()
    carousel_hub = hub[:-5] if hub.endswith("_free") else hub
    cooldowns = carousel_all.get(hub, []) or carousel_all.get(carousel_hub, [])
    now = int(time.time())
    blocked = set()
    perm_blocked = set()
    for e in cooldowns:
        consumed = e.get("fecha_consumo")
        rec = e.get("tiempo_recarga_segundos", 3600)
        is_perm = bool(e.get("quarantined_permanent")) or rec >= 86400 * 30
        if is_perm:
            perm_blocked.add(e.get("api_key"))
            blocked.add(e.get("api_key"))
        elif consumed and now < consumed + rec:
            blocked.add(e.get("api_key"))

    candidates = []
    seen = set()
    for kname in PROVIDER_KEY_POOLS.get(hub, []):
        val = vault.get(kname)
        if val and val not in blocked and val not in seen:
            candidates.append((kname, val))
            seen.add(val)
    # Siempre encadenar todas las keys activas del carrusel para rotacion completa ante 429 (nunca 401/403 cuarentenadas)
    for idx, e in enumerate(cooldowns):
        cval = str(e.get("api_key") or "").strip()
        if cval and cval not in blocked and cval not in seen:
            alias = (e.get("metadata") or {}).get("alias") or f"carousel_{carousel_hub}_{idx+1}"
            candidates.append((str(alias), cval))
            seen.add(cval)
    if not candidates:
        for kname in PROVIDER_KEY_POOLS.get(hub, []):
            val = vault.get(kname)
            if val and val not in perm_blocked and val not in seen:
                candidates.append((kname, val))
                seen.add(val)
    return candidates


def _http_post_json(url, headers, body, timeout=25):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _is_model_not_found(status_code, err_body):
    low = (err_body or "").lower()
    if status_code == 404:
        return True
    return status_code == 400 and any(
        tok in low
        for tok in (
            "model_not_found",
            "does not exist",
            "no longer available",
            "not found for api version",
            "unknown model",
            "not a valid model",
        )
    )


def _discover_live_model(kind, hub, base_url, key, failed_model, extra_headers=None):
    """Consulta /models en vivo ante HTTP 404 sin quemar claves del carrusel."""
    skip_kw = ("embed", "whisper", "guard", "tts", "image", "orpheus", "lyria", "audio", "realtime", "dall-e", "moderation", "aqa")
    try:
        if kind == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/models"
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "polydim-sabios/2.0", "x-goog-api-key": key},
            )
            with urllib.request.urlopen(req, timeout=8) as r:
                items = json.loads(r.read().decode("utf-8")).get("models", [])
            ids = [
                m["name"].replace("models/", "")
                for m in items
                if "generateContent" in m.get("supportedGenerationMethods", [])
                and not any(s in m["name"].lower() for s in skip_kw)
                and m["name"].replace("models/", "") != failed_model
            ]
            for pref in ("gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-flash-latest"):
                if pref in ids:
                    return pref
            return next((x for x in ids if "gemini-" in x or "gemma-" in x), None)
        url = f"{base_url.rstrip('/')}/models"
        headers = {"Authorization": f"Bearer {key}", "User-Agent": "polydim-sabios/2.0"}
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as r:
            items = json.loads(r.read().decode("utf-8")).get("data", [])
        ids = [
            m.get("id", "")
            for m in items
            if m.get("id") and m.get("id") != failed_model and not any(s in m["id"].lower() for s in skip_kw)
        ]
        if hub == "openrouter_free":
            free_ids = [x for x in ids if x == "openrouter/free" or x.endswith(":free")]
            for pref in ("openrouter/free", "google/gemma-4-31b-it:free", "z-ai/glm-5.3:free"):
                if pref in free_ids:
                    return pref
            return free_ids[0] if free_ids else None
        for pref in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "gemma-4-31B-it", "GLM-5.3"):
            if pref in ids:
                return pref
        return ids[0] if ids else None
    except Exception:
        return None


BILLING_402_COOLDOWN_SECONDS = 86400  # 24h fail-closed cooldown para HTTP 402 (sin creditos)
BILLING_402_MAX_ATTEMPTS = 2


def _call_with_rotation(hub, candidates, request_fn, label, model, discover_fn=None):
    """Ejecuta una llamada HTTP rotando claves ante 429, cuarentenando 401/403, enfriando 24h ante 402 (fail-closed) y auto-descubriendo ante 404."""
    t0 = time.time()
    last_err = "Sin claves configuradas en active_vault"
    tried_404_discovery = False
    billing_402_hits = 0
    for kname, key in candidates[:5]:
        try:
            text = request_fn(key, model)
            return {
                "sabio": label,
                "model": model,
                "hub": hub,
                "key_alias": kname,
                "status": "OK",
                "latency_ms": round((time.time() - t0) * 1000),
                "opinion": text.strip()[:max(600, getattr(request_fn, "clip_chars", 600))],
            }
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")[:240]
            last_err = f"HTTP {e.code} ({kname}): {err_body}"
            if _is_model_not_found(e.code, err_body):
                if discover_fn and not tried_404_discovery:
                    tried_404_discovery = True
                    alt_model = discover_fn(key, model)
                    if alt_model:
                        try:
                            text = request_fn(key, alt_model)
                            return {
                                "sabio": label,
                                "model": alt_model,
                                "replaced_obsolete_model": model,
                                "auto_discovered": True,
                                "hub": hub,
                                "key_alias": kname,
                                "status": "OK",
                                "latency_ms": round((time.time() - t0) * 1000),
                                "opinion": text.strip()[:max(600, getattr(request_fn, "clip_chars", 600))],
                            }
                        except Exception as e2:
                            last_err = f"HTTP {e.code} -> auto-discovery {alt_model} fail ({kname}): {e2}"
                break
            err_low = err_body.lower()
            if e.code in (401, 403):
                _quarantine_key_pg16(hub, kname, key, e.code, err_body)
                _mark_carousel_cooldown(hub, key, f"HTTP {e.code} QUARANTINED", permanent=True)
                continue
            if e.code == 402:
                billing_402_hits += 1
                _mark_carousel_cooldown(
                    hub,
                    key,
                    "HTTP 402 BILLING_EXHAUSTED",
                    cooldown_seconds=BILLING_402_COOLDOWN_SECONDS,
                )
                if billing_402_hits >= BILLING_402_MAX_ATTEMPTS:
                    break
                continue
            should_rotate = e.code == 429 or (
                e.code == 400 and any(w in err_low for w in ("credit", "balance", "billing", "quota"))
            )
            if should_rotate:
                _mark_carousel_cooldown(hub, key, f"HTTP {e.code}")
                continue
            break
        except Exception as e:
            last_err = f"{type(e).__name__} ({kname}): {e}"
            continue

    return {
        "sabio": label,
        "model": model,
        "hub": hub,
        "status": "FAIL",
        "latency_ms": round((time.time() - t0) * 1000),
        "error": last_err,
    }


def call_openai_compat(hub, base_url, model, prompt, max_tokens, vault, label, extra_headers=None, temperature=0.2):
    candidates = resolve_candidate_keys(hub, vault)
    url = f"{base_url.rstrip('/')}/chat/completions"

    def _do(key, target_model=model):
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "polydim-sabios/2.0",
        }
        if extra_headers:
            headers.update(extra_headers)
        effective_tokens = max(max_tokens * 4, 4096) if any(x in target_model for x in ("qwen4", "deepseek-v4", "kimi-k3.1", "gemini-4", "gpt-oss", "fable-5", "mythos-5", "astra", "glm-5.4", "grok-4.7")) else max_tokens
        body = {
            "model": target_model,
            "messages": [{"role": "user", "content": prompt}],
        }
        if "api.openai.com" in base_url or hub == "openai":
            body["max_completion_tokens"] = effective_tokens
        else:
            body["max_tokens"] = effective_tokens
            body["temperature"] = temperature
        if "openrouter.ai" in base_url:
            body["reasoning"] = {"max_tokens": 1024}
        req_timeout = 75
        data = _http_post_json(url, headers, body, timeout=req_timeout)
        msg = data["choices"][0]["message"]
        txt = (msg.get("content") or msg.get("reasoning_content") or msg.get("reasoning") or "").strip()
        if not txt:
            raise ValueError(f"Empty content returned by {target_model}")
        return txt

    _do.clip_chars = max(900, max_tokens * 6)
    res = _call_with_rotation(
        hub,
        candidates[:2] if hub == "kimi" else candidates,
        _do,
        label,
        model,
        discover_fn=lambda k, fm: _discover_live_model("openai", hub, base_url, k, fm, extra_headers=extra_headers),
    )
    if res.get("status") != "OK" and hub == "kimi":
        or_res = call_openai_compat(
            "openrouter",
            "https://openrouter.ai/api/v1",
            "moonshotai/kimi-k3.1-pro",
            prompt,
            max_tokens,
            vault,
            "Kimi K3.1 Pro (OpenRouter Failover)",
            extra_headers={"HTTP-Referer": "https://github.com/AGT1973/POLYDIM_EinSof", "X-Title": "POLYDIM-Sabios"},
        )
        if or_res.get("status") == "OK":
            return or_res
    return res


def call_anthropic(model, prompt, max_tokens, vault, label):
    candidates = resolve_candidate_keys("claude", vault)
    url = "https://api.anthropic.com/v1/messages"

    def _do(key, target_model=model):
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
            "User-Agent": "polydim-sabios/2.0",
        }
        body = {
            "model": target_model,
            "max_tokens": max(max_tokens * 3, 1536),
            "messages": [{"role": "user", "content": prompt}],
        }
        data = _http_post_json(url, headers, body)
        blocks = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text" and b.get("text")]
        if not blocks:
            blocks = [b.get("thinking", "") for b in data.get("content", []) if b.get("thinking")]
        txt = "\n".join(blocks).strip()
        if not txt:
            raise ValueError(f"Empty Anthropic response for {target_model}")
        return txt

    _do.clip_chars = max(900, max_tokens * 6)
    res = _call_with_rotation("claude", candidates, _do, label, model)
    if res.get("status") != "OK":
        or_res = call_openai_compat(
            "openrouter",
            "https://openrouter.ai/api/v1",
            "anthropic/claude-opus-5.5",
            prompt,
            max_tokens,
            vault,
            "Claude Opus 5.5 (OpenRouter Failover)",
            extra_headers={"HTTP-Referer": "https://github.com/AGT1973/POLYDIM_EinSof", "X-Title": "POLYDIM-Sabios"},
        )
        if or_res.get("status") == "OK":
            or_res["direct_claude_note"] = res.get("error", "")[:120]
            return or_res
    return res


def call_gemini(model, prompt, max_tokens, vault, label, hub="gemini"):
    candidates = resolve_candidate_keys(hub, vault)

    def _do(key, target_model=model):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{target_model}:generateContent"
        out_budget = max(max_tokens * 4, 4096) if "gemini-4" in target_model else max(max_tokens * 2, 1024)
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": out_budget, "temperature": 0.2},
        }
        data = _http_post_json(url, {"Content-Type": "application/json", "x-goog-api-key": key}, body, timeout=75)
        parts = data["candidates"][0]["content"]["parts"]
        answer_parts = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
        if not answer_parts:
            answer_parts = [p.get("text", "") for p in parts if p.get("text")]
        text = "".join(answer_parts).strip()
        if not text:
            raise ValueError(f"Empty response from {target_model} (thinking tokens exhausted output budget)")
        return text

    _do.clip_chars = max(600, max_tokens * 6)
    return _call_with_rotation(
        hub,
        candidates,
        _do,
        label,
        model,
        discover_fn=lambda k, fm: _discover_live_model("gemini", hub, "", k, fm),
    )


def probe_ollama_models():
    embed_kw = ("minilm", "embed", "bge", "nomic", "mxbai")
    for base in OLLAMA_CANDIDATES:
        try:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=3) as r:
                data = json.loads(r.read().decode("utf-8"))
                names = [
                    m["name"]
                    for m in data.get("models", [])
                    if not any(k in m["name"].lower() for k in embed_kw)
                ]
                return base, names
        except Exception:
            continue
    return None, []


def call_ollama(base, model, prompt, max_tokens):
    t0 = time.time()
    try:
        data = _http_post_json(
            f"{base}/api/generate",
            {"Content-Type": "application/json"},
            {
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.1, "num_predict": max_tokens},
            },
            timeout=90,
        )
        return {
            "sabio": f"ALADIN/Ollama ({model})",
            "model": model,
            "hub": "ollama_local",
            "status": "OK",
            "latency_ms": round((time.time() - t0) * 1000),
            "opinion": data.get("response", "").strip()[:600],
        }
    except Exception as e:
        return {
            "sabio": f"ALADIN/Ollama ({model})",
            "model": model,
            "hub": "ollama_local",
            "status": "FAIL",
            "latency_ms": round((time.time() - t0) * 1000),
            "error": str(e),
        }


def build_free_sabios_roster():
    """Roster Free-Tier ($0 USD) — Verificado contra catalogos /models vivos 2026-12-16."""
    or_headers = {"HTTP-Referer": "https://github.com/AGT1973/POLYDIM_EinSof", "X-Title": "POLYDIM-Sabios-Free"}
    return [
        {"label": "Groq Free (openai/gpt-oss-120b)", "kind": "openai", "hub": "groq", "base": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b", "tier": "FREE_0_USD"},
        {"label": "Groq Free (qwen/qwen3.8-27b)", "kind": "openai", "hub": "groq", "base": "https://api.groq.com/openai/v1", "model": "qwen/qwen3.8-27b", "tier": "FREE_0_USD"},
        {"label": "OpenRouter Free (openrouter/free)", "kind": "openai", "hub": "openrouter_free", "base": "https://openrouter.ai/api/v1", "model": "openrouter/free", "headers": or_headers, "tier": "FREE_0_USD"},
        {"label": "OpenRouter Free (google/gemma-4-31b-it:free)", "kind": "openai", "hub": "openrouter_free", "base": "https://openrouter.ai/api/v1", "model": "google/gemma-4-31b-it:free", "headers": or_headers, "tier": "FREE_0_USD"},
        {"label": "Google AI Studio Free (gemini-3-flash-preview)", "kind": "gemini", "hub": "gemini_free", "model": "gemini-3-flash-preview", "tier": "FREE_0_USD"},
        {"label": "Google AI Studio Free (gemini-3.1-flash-lite)", "kind": "gemini", "hub": "gemini_free", "model": "gemini-3.1-flash-lite", "tier": "FREE_0_USD"},
    ]


def build_sabios_roster(bailian_base):
    """Roster SOTA pago — Verificado contra catalogos vivos 2026-12-07."""
    or_headers = {"HTTP-Referer": "https://github.com/AGT1973/POLYDIM_EinSof", "X-Title": "POLYDIM-Sabios"}
    return [
        {"label": "Claude Opus 5.5 (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "anthropic/claude-opus-5.5", "headers": or_headers, "tier": "PAID", "advisory_only": True},
        {"label": "OpenAI Astra (Direct Paid $30)", "kind": "openai", "hub": "openai", "base": "https://api.openai.com/v1", "model": "gpt-6.2-astra", "tier": "PAID"},
        {"label": "OpenAI Astra Pro (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "openai/gpt-6.2-astra-pro", "headers": or_headers, "tier": "PAID"},
        {"label": "Google Gemini 3.8 Flash (Direct Paid)", "kind": "gemini", "hub": "gemini_paid", "model": "gemini-3.8-flash", "tier": "PAID"},
        {"label": "Google Gemini 4 (Direct Paid)", "kind": "gemini", "hub": "gemini_paid", "model": "gemini-4-hydrogen", "tier": "PAID"},
        {"label": "Google Neon (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "google/gemini-4-neon", "headers": or_headers, "tier": "PAID"},
        {"label": "Qwen3.8 Max (Bailian SG)", "kind": "openai", "hub": "bailian", "base": bailian_base, "model": "qwen3.8-max", "tier": "PAID"},
        {"label": "DeepSeek V4.1 Flash (Bailian SG)", "kind": "openai", "hub": "bailian", "base": bailian_base, "model": "deepseek-v4.1-flash", "tier": "PAID"},
        {"label": "DeepSeek V4 Pro (Direct Paid)", "kind": "openai", "hub": "deepseek", "base": "https://api.deepseek.com/v1", "model": "deepseek-v4-pro", "tier": "PAID"},
        {"label": "DeepSeek V4 Pro (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "deepseek/deepseek-v4-pro-0813", "headers": or_headers, "tier": "PAID"},
        {"label": "Qwen4 35B-A3B MoE (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "qwen/qwen4-35b-a3b", "headers": or_headers, "tier": "PAID"},
        {"label": "Zhipu Z.ai GLM-5.4 (Direct Paid)", "kind": "openai", "hub": "zhipu_paid", "base": "https://api.z.ai/api/paas/v4", "model": "glm-5.4", "tier": "PAID"},
        {"label": "Z.ai GLM-5.4 (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "z-ai/glm-5.4", "headers": or_headers, "tier": "PAID"},
        {"label": "Kimi K3.1 Pro (Moonshot Direct Paid)", "kind": "openai", "hub": "kimi_paid", "base": "https://api.moonshot.ai/v1", "model": "kimi-k3.1-pro", "temperature": 1.0, "tier": "PAID"},
        {"label": "Kimi K3.1 Pro (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "moonshotai/kimi-k3.1-pro", "headers": or_headers, "tier": "PAID"},
        {"label": "xAI Grok 4.7 (OpenRouter)", "kind": "openai", "hub": "openrouter", "base": "https://openrouter.ai/api/v1", "model": "x-ai/grok-4.7", "headers": or_headers, "tier": "PAID"},
        {"label": "Cerebras WSE (qwen-3.8-27b)", "kind": "openai", "hub": "cerebras", "base": "https://api.cerebras.ai/v1", "model": "qwen-3.8-27b", "tier": "PAID"},
    ]


_FLOAT_RE = r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?"
_JSON_TENSOR_RE = re.compile(rf"\[\s*{_FLOAT_RE}(?:\s*,\s*{_FLOAT_RE}){{5,}}\s*\]")
_MD_TABLE_RE = re.compile(rf"\|(?:\s*{_FLOAT_RE}\s*\|){{3,}}")


def _encode_tensor_with_helena(arr: np.ndarray, carrier_mode: str = "auto"):
    """Envuelve un tensor numpy usando encode_png_carrier o encode_4bit_quant_carrier."""
    use_png = carrier_mode == "png" or (carrier_mode == "auto" and 20 + arr.size * 4 <= 24576 and arr.size > 512)
    if use_png:
        png_bytes = encode_png_carrier(arr)
        digest = hashlib.blake2s(png_bytes, digest_size=8).hexdigest()
        b64_head = base64.b64encode(png_bytes).decode("ascii")[:64]
        tag = f"[HELENA_PNG_CARRIER: 128x64 elements={arr.size} bytes={len(png_bytes)} blake2s={digest} b64_head={b64_head}...]"
        meta = {"carrier": "HELENA_PNG_128x64", "elements": int(arr.size), "bytes": len(png_bytes), "blake2s": digest}
        return tag, meta

    q4 = encode_4bit_quant_carrier(arr)
    tag = f"[HELENA_4BIT_QUANT_CARRIER: elements={arr.size} char_len={q4['char_len']} b64={q4['payload_b64']}]"
    meta = {"carrier": q4["carrier"], "elements": int(arr.size), "char_len": q4["char_len"], "truncated": q4["b64_truncated"]}
    return tag, meta


def wrap_external_payload_helena(prompt: str, carrier_mode: str = "auto"):
    """
    Invariante Helena / Caché Activo (Regla 2 / Regla 3 / Regla 3.1):
    Intercepta arrays JSON numéricos o tablas Markdown densas y los envuelve
    con encode_4bit_quant_carrier / encode_png_carrier de helena_carrier_bridge.py.
    """
    carriers_applied = []

    def _replace_json_tensor(match):
        vals = json.loads(match.group(0))
        arr = np.asarray(vals, dtype=np.float32)
        tag, meta = _encode_tensor_with_helena(arr, carrier_mode=carrier_mode)
        carriers_applied.append(meta)
        return tag

    clean_text = _JSON_TENSOR_RE.sub(_replace_json_tensor, prompt)

    if _MD_TABLE_RE.search(clean_text):
        nums = [float(x) for x in re.findall(_FLOAT_RE, clean_text)]
        arr = np.asarray(nums if nums else [0.0], dtype=np.float32)
        tag, meta = _encode_tensor_with_helena(arr, carrier_mode=carrier_mode)
        carriers_applied.append(meta)
        clean_text = _MD_TABLE_RE.sub(f"| {tag} |", clean_text)

    if carriers_applied:
        clean_text += "\n\n[INVARIANTE GHOST/HELENA: Serialización 1D interceptada y envuelta con helena_carrier_bridge.py en S^(D-1).]"
    return clean_text, {
        "helena_bridge": "helena_carrier_bridge.py",
        "carrier_mode": carrier_mode,
        "carriers_applied": carriers_applied,
    }


def enforce_vector_only_under_cache(prompt: str, carrier_mode: str = "auto") -> str:
    clean_text, _ = wrap_external_payload_helena(prompt, carrier_mode=carrier_mode)
    return clean_text


def call_perplexity_verifier(prompt, max_tokens=400):
    """Step 6 /deep-council: verificacion academica hostil via Perplexity Sonar-Pro con fecha UTC y guardia anti-sesgo."""
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    anchored_prompt = (
        f"[SYSTEM CONTEXT: Current verified UTC date is {today_utc}.]\n"
        "Distinguish strictly between (A) concrete mathematical counterexamples or reproducible code bugs, "
        "and (B) absence of a single combined citation or post-cutoff papers. "
        "Do NOT reject novel valid combinations or 2026+ papers merely for lack of index coverage.\n\n"
        + prompt
    )
    vault, _ = load_vault_secrets()
    return call_openai_compat(
        "perplexity",
        "https://api.perplexity.ai",
        "sonar-pro",
        anchored_prompt,
        max_tokens,
        vault,
        "Perplexity Sonar-Pro (Step 6 Verifier)",
        temperature=0.1,
    )


async def run_sabios_fanout(
    prompt,
    max_tokens=160,
    dry_run=False,
    include_local=True,
    allow_paid=False,
    helena_carrier="auto",
    exclude_claude=False,
):
    prompt, helena_meta = wrap_external_payload_helena(prompt, carrier_mode=helena_carrier)
    vault, bailian_base = load_vault_secrets()
    free_roster = build_free_sabios_roster()
    paid_roster = build_sabios_roster(bailian_base)
    roster = free_roster + (paid_roster if allow_paid else [])
    if exclude_claude:
        roster = [item for item in roster if "claude" not in item.get("model", "").lower() and "claude" not in item.get("label", "").lower() and item.get("kind") != "claude"]
    ollama_base, ollama_models = probe_ollama_models() if include_local else (None, [])

    if dry_run:
        plan = []
        for item in roster:
            cands = resolve_candidate_keys(item["hub"], vault)
            plan.append({
                "sabio": item["label"],
                "tier": item["tier"],
                "advisory_only": bool(item.get("advisory_only", False)),
                "hub": item["hub"],
                "model": item["model"],
                "candidate_key_aliases": [c[0] for c in cands],
                "ready": len(cands) > 0,
            })
        return {
            "mode": "DRY_RUN",
            "cost_mode": "PAID_UNLOCKED" if allow_paid else "ZERO_USD_FREE_AND_LOCAL_ONLY",
            "allow_paid": allow_paid,
            "paid_blocked_count": 0 if allow_paid else len(paid_roster),
            "paid_blocked_sabios": [] if allow_paid else [p["label"] for p in paid_roster],
            "helena_envelope": helena_meta,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "api_sabios": plan,
            "ollama_online": bool(ollama_base),
            "ollama_models": ollama_models,
        }

    tasks = []
    for item in roster:
        kind = item["kind"]
        if kind == "openai":
            tasks.append(asyncio.to_thread(
                call_openai_compat,
                item["hub"], item["base"], item["model"], prompt, max_tokens,
                vault, item["label"], item.get("headers"), item.get("temperature", 0.2),
            ))
        elif kind == "claude":
            tasks.append(asyncio.to_thread(
                call_anthropic, item["model"], prompt, max_tokens, vault, item["label"]
            ))
        elif kind == "gemini":
            tasks.append(asyncio.to_thread(
                call_gemini, item["model"], prompt, max_tokens, vault, item["label"], item.get("hub", "gemini")
            ))

    if ollama_base and ollama_models:
        for slug in ollama_models[:1]:
            tasks.append(asyncio.to_thread(call_ollama, ollama_base, slug, prompt, max_tokens))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    ok_list, fail_list = [], []

    # --- CAG Output Truth Interceptor: Filter hallucinations from each sage ---
    try:
        sys.path.insert(0, str(Path(r"E:\POLYDIM_EINSOF\tools")))
        from cag_output_truth_interceptor import CagOutputTruthInterceptor
        _interceptor = CagOutputTruthInterceptor()
    except Exception:
        _interceptor = None

    for r in results:
        if isinstance(r, dict):
            if r.get("status") == "OK" and _interceptor:
                raw_text = str(r.get("opinion") or r.get("response", ""))
                try:
                    filtered = _interceptor.intercept_and_filter(raw_text, mode="filter_strict")
                    r["response_original"] = raw_text
                    r["response"] = filtered["sanitized_output"]
                    r["cag_interceptor"] = {
                        "status": filtered["status"],
                        "verified": filtered["verified_propositions_count"],
                        "discarded": filtered["discarded_propositions_count"],
                        "blake2s_seal": filtered["blake2s_seal"]
                    }
                except Exception:
                    pass  # On interceptor error, keep original response
            (ok_list if r.get("status") == "OK" else fail_list).append(r)
        else:
            fail_list.append({"sabio": "unknown", "status": "FAIL", "error": str(r)})

    ts = datetime.now(timezone.utc).isoformat()
    payload = {
        "timestamp": ts,
        "cost_mode": "PAID_UNLOCKED" if allow_paid else "ZERO_USD_FREE_AND_LOCAL_ONLY",
        "allow_paid": allow_paid,
        "helena_envelope": helena_meta,
        "prompt": prompt,
        "total_consultadas": len(tasks),
        "total_validas": len(ok_list),
        "opiniones": ok_list,
        "fallos": fail_list,
    }
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO active_vault (category, key_name, value, notes)
            VALUES ('sabios_deliberations', %s, %s, %s)
            ON CONFLICT (category, key_name) DO UPDATE SET value=EXCLUDED.value, updated_at=CURRENT_TIMESTAMP;
            """,
            (
                f"DELIBERATION_{'SOTA_PAID' if allow_paid else 'FREE_0USD'}_{int(time.time())}",
                json.dumps(payload, ensure_ascii=False),
                "Deliberacion real SOTA APIs pagas + Free-Tier + local" if allow_paid else "Deliberacion soberana $0 USD (ALADIN local + Free-Tier)",
            ),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass
    return payload


def main():
    parser = argparse.ArgumentParser(description="Tribunal de Sabios SOTA Dispatcher v2.2 (SOTA + Helena)")
    parser.add_argument("prompt", nargs="?", default="Evaluar en una linea la invariancia Stiefel X^T X = I_k.")
    parser.add_argument("--max-tokens", type=int, default=160)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-paid", "--paid", dest="allow_paid", action="store_true", help="Habilita explícitamente modelos pagos (requiere autorización / /deep-council).")
    parser.add_argument("--free-only", action="store_true", help="Restringe el despacho a ALADIN local y Free-Tier Pools ($0 USD, valor por defecto).")
    parser.add_argument("--no-local", action="store_true")
    parser.add_argument("--no-claude", action="store_true", help="Excluye modelos Claude del fanout (SOTA anti-sesgo).")
    parser.add_argument("--helena-carrier", choices=["auto", "4bit", "png"], default="auto", help="Modo de envolvente Helena para payloads externos.")
    args = parser.parse_args()

    allow_paid = bool(args.allow_paid and not args.free_only)

    res = asyncio.run(run_sabios_fanout(
        args.prompt,
        max_tokens=args.max_tokens,
        dry_run=args.dry_run,
        include_local=not args.no_local,
        allow_paid=allow_paid,
        helena_carrier=args.helena_carrier,
        exclude_claude=args.no_claude,
    ))
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
