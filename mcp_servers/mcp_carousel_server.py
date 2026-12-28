#!/usr/bin/env python3
"""
MCP Carousel Server v3.0 - Extensible & Dynamic Hub Architecture
Permite añadir nuevos Hubs, nuevas API Keys, modificar perfiles de recarga/costo
y actualizar la base de datos de cuotas dinámicamente en tiempo de ejecución.
"""

import contextlib
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_DEFAULT_CONFIG_DIR = Path.home() / ".gemini" / "config"
STATE_FILE = os.environ.get("POLYDIM_CAROUSEL_STATE_FILE") or str(_DEFAULT_CONFIG_DIR / "mcp_carousel_state.json")
HUBS_META_FILE = os.environ.get("POLYDIM_CAROUSEL_HUBS_FILE") or str(_DEFAULT_CONFIG_DIR / "mcp_hubs_registry.json")
_SUITE_SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / "scripts")
MAX_RPC_LINE_BYTES = 1024 * 1024  # 1 MiB cap per JSON-RPC stdio line


def _compute_key_handle(api_key: str) -> str:
    if not isinstance(api_key, str) or not api_key:
        return ""
    return "kh_" + hashlib.blake2s(api_key.encode("utf-8"), digest_size=8).hexdigest()


def _mask_api_key(api_key: str) -> str:
    if not isinstance(api_key, str) or not api_key:
        return ""
    if len(api_key) < 12:
        return "***REDACTED***"
    return f"{api_key[:4]}...{api_key[-4:]}"


_CACHED_WIN_USER_SID: str | None = None
_ACL_HARDENED_PATHS: set[str] = set()


def _get_windows_user_sid() -> str:
    global _CACHED_WIN_USER_SID
    if _CACHED_WIN_USER_SID is not None:
        return _CACHED_WIN_USER_SID
    if os.name != "nt":
        _CACHED_WIN_USER_SID = ""
        return ""
    try:
        proc = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            rows = list(csv.reader(io.StringIO(proc.stdout.strip())))
            if rows and len(rows[0]) >= 2 and rows[0][1].strip().startswith("S-1-"):
                _CACHED_WIN_USER_SID = rows[0][1].strip()
                return _CACHED_WIN_USER_SID
    except Exception:
        pass
    _CACHED_WIN_USER_SID = ""
    return ""


def _restrict_owner_only_acl(target_path: str, force: bool = False) -> None:
    abs_target = os.path.abspath(target_path)
    try:
        os.chmod(abs_target, 0o600)
    except OSError:
        pass
    if os.name != "nt":
        return
    if not force and abs_target in _ACL_HARDENED_PATHS:
        return
    sid = _get_windows_user_sid()
    if not sid:
        return
    try:
        proc = subprocess.run(
            [
                "icacls",
                abs_target,
                "/inheritance:r",
                "/grant:r",
                f"*{sid}:(F)",
                "*S-1-5-18:(F)",
                "*S-1-5-32-544:(F)",
            ],
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            _ACL_HARDENED_PATHS.add(abs_target)
    except Exception:
        pass


@contextlib.contextmanager
def _exclusive_file_lock(target_path: str):
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    lock_path = f"{target_path}.lock"
    fh = open(lock_path, "a+b")
    try:
        _restrict_owner_only_acl(lock_path)
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            for attempt in range(50):
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if attempt == 49:
                        raise
                    time.sleep(0.02)
            try:
                yield
            finally:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    finally:
        fh.close()


def _atomic_write_json(target_path: str, payload: object) -> None:
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    with _exclusive_file_lock(target_path):
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp_carousel_", suffix=".json", dir=parent)
        try:
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            for attempt in range(6):
                try:
                    os.replace(tmp_path, target_path)
                    tmp_path = ""
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.02)
            _restrict_owner_only_acl(target_path, force=True)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

# Perfiles de razonabilidad y límites por defecto para Hubs estándar
DEFAULT_PROFILES = {
    "claude": {"tiempo_recarga_horas": 1.0, "max_rpm": 10000, "costo_relativo": "tier_pay_usd_15.01", "prioridad": 1},
    "anthropic": {"tiempo_recarga_horas": 1.0, "max_rpm": 10000, "costo_relativo": "tier_pay_usd_15.01", "prioridad": 1},
    "cerebras": {"tiempo_recarga_horas": 5.0, "max_rpm": 30, "costo_relativo": "gratis_rapido", "prioridad": 1},
    "groq": {"tiempo_recarga_horas": 5.0, "max_rpm": 30, "costo_relativo": "gratis_rapido", "prioridad": 1},
    "sambanova": {"tiempo_recarga_horas": 6.0, "max_rpm": 20, "costo_relativo": "gratis_medio", "prioridad": 2},
    "deepseek": {"tiempo_recarga_horas": 12.0, "max_rpm": 60, "costo_relativo": "pago_ultra_economico_offpeak", "prioridad": 2},
    "gemini": {"tiempo_recarga_horas": 24.0, "max_rpm": 15, "costo_relativo": "gratis_cuota_diaria", "prioridad": 3},
    "kimi": {"tiempo_recarga_horas": 24.0, "max_rpm": 20, "costo_relativo": "pago_moderado", "prioridad": 3},
    "hf": {"tiempo_recarga_horas": 24.0, "max_rpm": 10, "costo_relativo": "gratis_rate_limited", "prioridad": 4},
    "nvidia": {"tiempo_recarga_horas": 48.0, "max_rpm": 10, "costo_relativo": "credito_finito", "prioridad": 4},
    "kaggle": {"tiempo_recarga_horas": 72.0, "max_rpm": 5, "costo_relativo": "computo_pesado_gpu_tpu", "prioridad": 5},
    "colab": {"tiempo_recarga_horas": 12.0, "max_rpm": 10, "costo_relativo": "computo_interactivo", "prioridad": 5},
    "openrouter": {"tiempo_recarga_horas": 24.0, "max_rpm": 20, "costo_relativo": "estandar", "prioridad": 3},
    "bailian": {"tiempo_recarga_horas": 1.0, "max_rpm": 120, "costo_relativo": "pago_singapur_sota", "prioridad": 1}
}

def load_hubs_registry():
    if os.path.exists(HUBS_META_FILE):
        try:
            with open(HUBS_META_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return DEFAULT_PROFILES.copy()

def save_hubs_registry(registry):
    try:
        _atomic_write_json(HUBS_META_FILE, registry)
    except Exception as e:
        sys.stderr.write(f"Error guardando registro de hubs: {e}\n")

def load_matrix():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_matrix(matrix):
    try:
        _atomic_write_json(STATE_FILE, matrix)
    except Exception as e:
        sys.stderr.write(f"Error guardando matriz: {e}\n")

def register_or_update_hub(hub_name: str, tiempo_recarga_horas: float, costo_relativo: str = "personalizado", max_rpm: int = 20, prioridad: int = 3):
    """Permite dar de alta un Hub completamente nuevo o actualizar sus parámetros."""
    registry = load_hubs_registry()
    hub = hub_name.lower().strip()
    
    registry[hub] = {
        "tiempo_recarga_horas": float(tiempo_recarga_horas),
        "max_rpm": int(max_rpm),
        "costo_relativo": str(costo_relativo),
        "prioridad": int(prioridad)
    }
    save_hubs_registry(registry)
    
    # Inicializar espacio en matriz de claves si no existe
    matrix = load_matrix()
    if hub not in matrix:
        matrix[hub] = []
        save_matrix(matrix)
        
    return f"[OK] Hub '{hub}' registrado/actualizado exitosamente con periodo de recarga de {tiempo_recarga_horas}h y perfil '{costo_relativo}'."

def register_key(hub_name: str, api_key: str, custom_cooldown_hours: float = None, metadata: dict = None):
    """Agrega o actualiza una API Key dentro de cualquier Hub (existente o nuevo)."""
    registry = load_hubs_registry()
    matrix = load_matrix()
    hub = hub_name.lower().strip()
    
    # Si el hub no está en el registro, darlo de alta automáticamente con perfil por defecto
    if hub not in registry:
        register_or_update_hub(hub, custom_cooldown_hours or 12.0)
        registry = load_hubs_registry()
        
    hub_profile = registry.get(hub, {"tiempo_recarga_horas": 12.0})
    final_h = custom_cooldown_hours if custom_cooldown_hours is not None else hub_profile.get("tiempo_recarga_horas", 12.0)
    recharge_sec = int(final_h * 3600)
    
    entries = matrix.setdefault(hub, [])
    
    for e in entries:
        if e.get("api_key") == api_key:
            e["tiempo_recarga_segundos"] = recharge_sec
            if metadata:
                e["metadata"] = metadata
            save_matrix(matrix)
            return f"[OK] Clave de {hub} actualizada con periodo de recarga de {final_h}h."
            
    entries.append({
        "hub": hub,
        "api_key": api_key,
        "fecha_consumo": None,
        "tiempo_recarga_segundos": recharge_sec,
        "is_active": True,
        "peticiones_hoy": 0,
        "veces_agotada": 0,
        "metadata": metadata or {}
    })
    save_matrix(matrix)
    return f"[OK] Nueva clave añadida al Hub '{hub}' con periodo de {final_h}h."

def get_optimal_key(hub_name: str, urgency: str = "normal"):
    registry = load_hubs_registry()
    matrix = load_matrix()
    hub = hub_name.lower().strip()
    profile = registry.get(hub, {"tiempo_recarga_horas": 12.0, "costo_relativo": "estandar"})
    now = int(time.time())
    
    entries = matrix.get(hub, [])
    if not entries:
        return None, f"No hay claves registradas en el carrusel para el Hub '{hub}'."

    active_keys = []
    cooldown_keys = []

    for entry in entries:
        consumed_at = entry.get("fecha_consumo")
        recharge_sec = entry.get("tiempo_recarga_segundos", int(profile["tiempo_recarga_horas"] * 3600))
        
        if consumed_at is not None:
            if now >= consumed_at + recharge_sec:
                # AUTO-RECUPERACIÓN: El tiempo de recarga ya concluyó
                entry["fecha_consumo"] = None
                entry["is_active"] = True
                active_keys.append(entry)
            else:
                eta = (consumed_at + recharge_sec) - now
                entry["is_active"] = False
                entry["eta_segundos"] = eta
                cooldown_keys.append(entry)
        else:
            entry["is_active"] = True
            active_keys.append(entry)

    # Ordenar en enfriamiento por ETA más próximo
    cooldown_keys.sort(key=lambda x: x.get("eta_segundos", 999999))
    matrix[hub] = active_keys + cooldown_keys
    save_matrix(matrix)

    if active_keys:
        # Prioridad absoluta a claves de TIER PAGO sobre TIER FREE
        paid_active = [k for k in active_keys if k.get("tipo") == "pago" or k.get("metadata", {}).get("tipo") == "pago"]
        if paid_active:
            chosen = paid_active[0]
        else:
            chosen = active_keys[0]

        chosen["ultima_peticion_timestamp"] = now
        chosen["peticiones_hoy"] = chosen.get("peticiones_hoy", 0) + 1
        save_matrix(matrix)

        tipo_str = chosen.get("tipo") or chosen.get("metadata", {}).get("tipo", "pago")
        return chosen.get("api_key"), f"[OK] Clave activa para {hub} (Tipo: {tipo_str}, Costo: {profile.get('costo_relativo')}, Recarga: {profile.get('tiempo_recarga_horas')}h)."
    else:
        next_ready = cooldown_keys[0]
        eta_m = next_ready.get("eta_segundos", 0) // 60
        eta_h = eta_m // 60
        eta_m_rem = eta_m % 60
        return None, f"[COOLDOWN ACTIVO] Todas las claves de {hub} están descansando. Próxima disponible en {eta_h}h {eta_m_rem}m."

def mark_exhausted(hub_name: str, api_key: str, reason: str = "HTTP 429 Quota Exceeded"):
    registry = load_hubs_registry()
    matrix = load_matrix()
    hub = hub_name.lower().strip()
    now = int(time.time())
    if not isinstance(api_key, str) or not api_key.strip():
        return False, "Identificador de clave vacio."
    needle = api_key.strip()
    
    entries = matrix.get(hub, [])
    found = False
    for entry in entries:
        raw_k = entry.get("api_key", "")
        if raw_k and (raw_k == needle or _compute_key_handle(raw_k) == needle):
            entry["fecha_consumo"] = now
            entry["is_active"] = False
            entry["ultimo_motivo_paro"] = reason
            entry["veces_agotada"] = entry.get("veces_agotada", 0) + 1
            found = True
            break
            
    if found:
        save_matrix(matrix)
        recharge_h = registry.get(hub, {}).get("tiempo_recarga_horas", 12.0)
        return True, f"Clave de {hub} puesta en enfriamiento a las {time.ctime(now)}. Se reactivará automáticamente en {recharge_h} horas."
    return False, "Clave no encontrada."

def full_status_report():
    registry = load_hubs_registry()
    matrix = load_matrix()
    now = int(time.time())
    
    report = {
        "timestamp": time.ctime(now),
        "total_hubs_registrados": len(registry),
        "hubs": {}
    }
    
    for hub, profile in registry.items():
        entries = matrix.get(hub, [])
        activas = 0
        cooldown = 0
        detail = []
        
        for e in entries:
            consumed = e.get("fecha_consumo")
            recharge_sec = e.get("tiempo_recarga_segundos", int(profile.get("tiempo_recarga_horas", 12.0) * 3600))
            if consumed is not None:
                if now >= consumed + recharge_sec:
                    estado = "🟢 RECUPERADA (Lista)"
                    eta = "Disponible ahora"
                    activas += 1
                else:
                    estado = "🔴 ENFRIAMIENTO (429)"
                    rem = (consumed + recharge_sec) - now
                    eta = f"{rem//3600}h {(rem%3600)//60}m restantes"
                    cooldown += 1
            else:
                estado = "🟢 ACTIVA (Fresca)"
                eta = "Disponible ahora"
                activas += 1
                
            detail.append({
                "key_handle": _compute_key_handle(e.get("api_key", "")),
                "clave": _mask_api_key(e.get("api_key", "")),
                "estado": estado,
                "fecha_consumo": time.ctime(consumed) if consumed else "Nunca",
                "tiempo_recarga_horas": recharge_sec / 3600.0,
                "tiempo_restante": eta,
                "peticiones_hoy": e.get("peticiones_hoy", 0),
                "veces_agotada": e.get("veces_agotada", 0),
                "metadata": e.get("metadata", {})
            })
            
        report["hubs"][hub] = {
            "perfil": profile,
            "claves_activas": activas,
            "claves_en_enfriamiento": cooldown,
            "claves": detail
        }
    return report

def handle_request(req):
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
        req_id = req.get("id") if isinstance(req, dict) else None
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON-RPC 2.0 object"},
        }
    req_id = req.get("id")
    method = req.get("method")
    if not isinstance(method, str):
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32600, "message": "Invalid Request: method must be string"},
        }

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mcp-carousel-orchestrator", "version": "3.1.0"},
            },
        }
    elif method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "carousel_get_key",
                        "description": "Obtiene el handle opaco y metadatos de la clave activa óptima para cualquier hub (sin exponer el secreto crudo).",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "hub": {"type": "string", "description": "Nombre del hub"}
                            },
                            "required": ["hub"],
                        },
                    },
                    {
                        "name": "carousel_mark_exhausted",
                        "description": "Marca una clave como consumida (429) usando su key_handle (o api_key), iniciando su enfriamiento.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "hub": {"type": "string"},
                                "key_handle": {"type": "string", "description": "Handle opaco kh_... retornado por carousel_get_key"},
                                "api_key": {"type": "string"},
                                "reason": {"type": "string"},
                            },
                            "required": ["hub"],
                        },
                    },
                    {
                        "name": "carousel_register_new_hub",
                        "description": "Registra un NUEVO Hub o actualiza sus parámetros (periodo de recarga, costo, RPM).",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "hub": {"type": "string", "description": "Nombre único del nuevo Hub (ej: mistral, cohere, lambda_cloud)"},
                                "recharge_hours": {"type": "number", "description": "Periodo de recarga en horas (ej: 6.0, 24.0)"},
                                "cost_profile": {"type": "string", "description": "Perfil de costo (gratis, pago_bajo, computo_pesado, etc.)"},
                                "max_rpm": {"type": "integer", "description": "Límite de peticiones por minuto (RPM)"},
                            },
                            "required": ["hub", "recharge_hours"],
                        },
                    },
                    {
                        "name": "carousel_register_key",
                        "description": "Agrega una nueva API Key o datos adicionales a cualquier Hub (existente o nuevo).",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "hub": {"type": "string"},
                                "api_key": {"type": "string"},
                                "recharge_hours": {"type": "number"},
                                "metadata": {"type": "object", "description": "Datos adicionales personalizados (ej: cuenta, usuario, notas)"},
                            },
                            "required": ["hub", "api_key"],
                        },
                    },
                    {
                        "name": "carousel_reasonability_report",
                        "description": "Genera el reporte completo de todos los Hubs, claves enmascaradas, estados de enfriamiento y datos dinámicos.",
                        "inputSchema": {"type": "object", "properties": {}},
                    },
                    {
                        "name": "carousel_dispatch_sabios",
                        "description": "Ejecuta una deliberacion real y paralela del Tribunal de Sabios usando rotacion del carrusel.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "prompt": {"type": "string", "description": "Consulta tecnica o problema para el Tribunal de Sabios."},
                                "max_tokens": {"type": "integer", "description": "Limite de tokens por sabio (defecto 160)."},
                                "include_local": {"type": "boolean", "description": "Incluir nodos locales ALADIN/Ollama si estan en linea (defecto true)."},
                                "allow_paid": {"type": "boolean", "description": "false = /council Free-Tier ($0 USD, defecto); true = /deep-council SOTA pagas + free."},
                            },
                            "required": ["prompt"],
                        },
                    },
                    {
                        "name": "carousel_sync_vault_keys",
                        "description": "Sincroniza en caliente las claves activas desde PostgreSQL active_vault hacia la matriz del carrusel sin exponer secretos.",
                        "inputSchema": {"type": "object", "properties": {}},
                    },
                ]
            },
        }
    elif method == "tools/call":
        params = req.get("params")
        if not isinstance(params, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid params: expected object"},
            }
        name = params.get("name")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid arguments: expected object"},
            }

        if name == "carousel_get_key":
            hub = str(args.get("hub", ""))
            key, msg = get_optimal_key(hub)
            text_out = json.dumps(
                {
                    "hub": hub,
                    "available": key is not None,
                    "key_handle": _compute_key_handle(key) if key else None,
                    "api_key_masked": _mask_api_key(key) if key else None,
                    "api_key_redacted": True,
                    "info": msg,
                },
                indent=2,
            )
        elif name == "carousel_mark_exhausted":
            hub = str(args.get("hub", ""))
            k = str(args.get("key_handle") or args.get("api_key") or "")
            r = str(args.get("reason", "429 Quota Exceeded"))
            ok, msg = mark_exhausted(hub, k, r)
            text_out = json.dumps({"success": ok, "message": msg}, indent=2)
        elif name == "carousel_register_new_hub":
            hub = str(args.get("hub", ""))
            h = float(args.get("recharge_hours", 12.0))
            c = str(args.get("cost_profile", "personalizado"))
            rpm = int(args.get("max_rpm", 20))
            msg = register_or_update_hub(hub, h, c, rpm)
            text_out = json.dumps({"message": msg}, indent=2)
        elif name == "carousel_register_key":
            hub = str(args.get("hub", ""))
            k = str(args.get("api_key", ""))
            h = args.get("recharge_hours")
            meta = args.get("metadata", {})
            msg = register_key(hub, k, float(h) if h is not None else None, meta if isinstance(meta, dict) else {})
            text_out = json.dumps({"message": msg}, indent=2)
        elif name == "carousel_reasonability_report":
            rep = full_status_report()
            text_out = json.dumps(rep, indent=2)
        elif name == "carousel_dispatch_sabios":
            import asyncio
            if _SUITE_SCRIPTS_DIR not in sys.path:
                sys.path.insert(0, _SUITE_SCRIPTS_DIR)
            import sabios_dispatcher
            p_txt = str(args.get("prompt", ""))
            m_tok = int(args.get("max_tokens", 160))
            inc_loc = bool(args.get("include_local", True))
            allow_paid = bool(args.get("allow_paid", False))
            res_sabios = asyncio.run(
                sabios_dispatcher.run_sabios_fanout(
                    p_txt, max_tokens=m_tok, include_local=inc_loc, allow_paid=allow_paid
                )
            )
            text_out = json.dumps(res_sabios, ensure_ascii=False, indent=2)
        elif name == "carousel_sync_vault_keys":
            if _SUITE_SCRIPTS_DIR not in sys.path:
                sys.path.insert(0, _SUITE_SCRIPTS_DIR)
            import sabios_dispatcher
            vault, _ = sabios_dispatcher.load_vault_secrets()
            synced = {}
            for hub, key_names in sabios_dispatcher.PROVIDER_KEY_POOLS.items():
                cnt = 0
                for kn in key_names:
                    if kn in vault:
                        register_key(hub, vault[kn], metadata={"alias": kn, "tipo": "pago"})
                        cnt += 1
                synced[hub] = cnt
            text_out = json.dumps({"status": "SYNCED_FROM_ACTIVE_VAULT", "hubs_key_counts": synced}, indent=2)
        else:
            text_out = f"Herramienta desconocida: {name}"

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": text_out}]},
        }
    else:
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}


def main():
    while True:
        line = sys.stdin.readline(MAX_RPC_LINE_BYTES + 1)
        if not line:
            break
        if len(line) > MAX_RPC_LINE_BYTES and not line.endswith("\n"):
            # Drain remainder of oversized line to keep framing recoverable
            while True:
                chunk = sys.stdin.readline(65536)
                if not chunk or chunk.endswith("\n"):
                    break
            err_res = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": f"JSON-RPC frame exceeds {MAX_RPC_LINE_BYTES} byte limit"},
            }
            sys.stdout.write(json.dumps(err_res) + "\n")
            sys.stdout.flush()
            continue
        try:
            req = json.loads(line)
            res = handle_request(req)
            sys.stdout.write(json.dumps(res) + "\n")
            sys.stdout.flush()
        except json.JSONDecodeError as e:
            err_res = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {e}"}}
            sys.stdout.write(json.dumps(err_res) + "\n")
            sys.stdout.flush()
        except Exception as e:
            err_res = {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": str(e)[:256]}}
            sys.stdout.write(json.dumps(err_res) + "\n")
            sys.stdout.flush()

if __name__ == "__main__":
    main()
