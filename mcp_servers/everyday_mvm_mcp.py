#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
everyday_mvm_mcp.py — Servidor MCP stdio JSON-RPC 2.0 con MVM Embebida + MathesisDuckVM
=======================================================================================
Recibe documentos .md o payloads JSON en la frontera humana, valida y canoniza hacia un
IR estructurado con procedencia (`input_sha256`), ejecuta el programa `.mth` del MVM
EN TIEMPO REAL SIN COMPILAR vía `MathesisDuckVM` (o `AOT` opcional) y publica tensores
FP64 en `PmtpShmBus` retornando únicamente `SLAB_ID`, capability token y recibo
verificado (0 tokens internos).

Endurecimiento /redteam ALADIN (2026-12-09):
  - Registro único canónico: `EVERYDAY_MVM_SPECS` gobierna ID, rol, dominio, keywords y
    `output_reg` (eliminada la desincronización MVM-02 vs MVM-03).
  - Prohibido `except Exception` con fallback silencioso a texto en `_json_to_edge_features`;
    además rechaza claves JSON duplicadas (`object_pairs_hook`), `NaN`/`Infinity`, `bool`,
    `None`, arrays irregulares y enteros > 2^53.
  - Compuerta de admisibilidad no tautológica: verifica parseo real del AST `.mth`, exige
    que `MathesisDuckVM` alcance `HALT_EQUILIBRIUM` y escriba explícitamente `spec.output_reg`,
    y evalúa `PmtpAdmissibilityGate` del tensor de salida frente al prototipo ortonormal
    de la clase ganadora (`grassmann_quotient` / Gate 2 Stiefel exacto).
  - Prefijo SHM impredecible por sesión (`secrets.token_hex(6)`), capability `slab_token`
    HMAC-BLAKE2s por slab, y desalojo FIFO controlado antes de saturar `max_slabs`.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import sys
import unicodedata
import urllib.parse
import urllib.request
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# Proteger stdout exclusivamente para JSON-RPC 2.0 y forzar UTF-8 en stdio Windows (cp1252-safe)
for _stream_name in ("stdin", "stdout", "stderr"):
    _st = getattr(sys, _stream_name, None)
    if _st is not None and hasattr(_st, "reconfigure"):
        try:
            _st.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass
_REAL_STDOUT = sys.stdout
sys.stdout = sys.stderr

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from talos_tap._security import (
    MAX_MCP_ERROR_CHARS as _MAX_MCP_ERROR_CHARS,
    build_no_redirect_opener as _build_no_redirect_opener,
    read_bounded_http_json as _read_bounded_http_json,
    redact_secrets as _redact_secrets,
)

import mthc
from einsof_mvm_lab.everyday_mvms import (
    EVERYDAY_MVM_SPECS,
    EverydayMvmSwarm,
    ZeroTokenProtocolViolation,
    _prototype_basis,
    safe_polar_project_fp64,
)
from einsof_mvm_lab.mathesis_duck_vm import (
    MAX_JSON_DEPTH,
    MathesisDuckVM,
    duck_coerce_to_stiefel,
    extract_typed_features,
)
from pmtp.pmtp_aladin import AladinTelepathyClient
from pmtp.pmtp_realtime_loop import (
    ActionRiskClass,
    SafetyCommitBlockedError,
    SpeculativeSafetyGate,
)
from pmtp.pmtp_tangent_stream import (
    StiefelTangentStreamDecoder,
    StiefelTangentStreamEncoder,
)

MAX_INPUT_BYTES = 256 * 1024  # 256 KB fail-closed cap contra DoS
MAX_JSON_NODES = 4096
MAX_ACTIVE_SLABS = 48
ALADIN_OLLAMA_EMBED_URL = os.environ.get("ALADIN_OLLAMA_EMBED_URL", "http://192.168.100.21:11434/api/embeddings")
MVM_EMBED_MODEL = os.environ.get("MVM_EMBED_MODEL", "nomic-embed-text:latest")

_SESSION_SECRET = secrets.token_bytes(32)
_SESSION_SHM_NONCE = secrets.token_hex(3)
_SGTP_AUTH_KEY16 = hashlib.blake2s(_SESSION_SECRET, digest_size=16, person=b"mvm_sgtp").digest()
_SWARM: Optional[EverydayMvmSwarm] = None
_DUCK_VM: Optional[MathesisDuckVM] = None
_SAFETY_GATE: Optional[SpeculativeSafetyGate] = None
_SGTP_ENCODER: Optional[StiefelTangentStreamEncoder] = None
_SGTP_DECODER: Optional[StiefelTangentStreamDecoder] = None
_SLAB_METADATA: "OrderedDict[int, Dict[str, Any]]" = OrderedDict()
_SEMANTIC_CENTROID_CACHE: Dict[str, np.ndarray] = {}


def _get_swarm() -> EverydayMvmSwarm:
    global _SWARM
    if _SWARM is None:
        # macOS POSIX shm_open caps total name length at 31 bytes (leading '/' + prefix + 14B suffix)
        _SWARM = EverydayMvmSwarm(shm_prefix=f"mvm_{_SESSION_SHM_NONCE}")
    return _SWARM


def _get_safety_gate() -> SpeculativeSafetyGate:
    global _SAFETY_GATE
    if _SAFETY_GATE is None:
        _SAFETY_GATE = SpeculativeSafetyGate(admissibility_gate=_get_swarm().gate)
    return _SAFETY_GATE


def _get_sgtp_pair() -> Tuple[StiefelTangentStreamEncoder, StiefelTangentStreamDecoder]:
    global _SGTP_ENCODER, _SGTP_DECODER
    if _SGTP_ENCODER is None or _SGTP_DECODER is None:
        _SGTP_ENCODER = StiefelTangentStreamEncoder(auth_key16=_SGTP_AUTH_KEY16)
        _SGTP_DECODER = StiefelTangentStreamDecoder(auth_key16=_SGTP_AUTH_KEY16)
    return _SGTP_ENCODER, _SGTP_DECODER


def _read_slab_tensor(swarm: EverydayMvmSwarm, slab_id: int, slab_token: Optional[str]) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Lee un slab verificado por capability token desde PmtpShmBus (fail-closed)."""
    if slab_id not in swarm.bus.slabs or slab_id not in _SLAB_METADATA:
        raise KeyError(f"SLAB_ID {slab_id} not registered on PmtpShmBus")
    meta = _SLAB_METADATA[slab_id]
    if not _verify_slab_token(slab_id, slab_token, meta):
        raise PermissionError("Invalid slab_token capability for requested SLAB_ID")
    slot, _gen = swarm.bus.acquire_reader_lease(slab_id=slab_id)
    try:
        info = swarm.bus.slabs[slab_id]
        shm = info["shm"]
        offset = 64 + (slot * info["payload_bytes"])
        view = np.ndarray(shape=(info["num_elements"],), dtype=np.float64, buffer=shm.buf, offset=offset)
        arr = view.copy().reshape(meta["shape"])
    finally:
        swarm.bus.release_reader_lease(slab_id=slab_id, slot=slot)
    return arr, meta


def _parse_risk_class(risk_raw: Any) -> Optional[ActionRiskClass]:
    if not risk_raw:
        return None
    key = str(risk_raw).strip().upper()
    if key not in ActionRiskClass.__members__:
        raise ValueError(f"Unknown risk_class '{risk_raw}'; expected one of {list(ActionRiskClass.__members__)}")
    return ActionRiskClass[key]


def _get_duck_vm() -> MathesisDuckVM:
    global _DUCK_VM
    if _DUCK_VM is None:
        _DUCK_VM = MathesisDuckVM(session_salt="everyday_mvm_mcp_v2")
    return _DUCK_VM


def _mint_slab_token(slab_id: int, mvm_id: str, shape: Tuple[int, int]) -> str:
    msg = f"{slab_id}|{mvm_id}|{shape[0]}x{shape[1]}".encode("utf-8")
    return hmac.new(_SESSION_SECRET, msg, hashlib.blake2s).hexdigest()[:32]


def _verify_slab_token(slab_id: int, token: Optional[str], meta: Dict[str, Any]) -> bool:
    if not isinstance(meta, dict):
        return False
    expected = meta.get("slab_token", "")
    if not isinstance(expected, str) or not expected:
        return False
    if not isinstance(token, str) or not token:
        return False
    if not hmac.compare_digest(token, expected):
        return False
    mvm_id = meta.get("mvm_id")
    shape = meta.get("shape")
    if not isinstance(mvm_id, str) or not mvm_id:
        return False
    if not isinstance(shape, (tuple, list)) or len(shape) != 2:
        return False
    try:
        bound_expected = _mint_slab_token(int(slab_id), mvm_id, (int(shape[0]), int(shape[1])))
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(token, bound_expected)


def _allocate_next_slab_id(swarm: EverydayMvmSwarm) -> int:
    max_s = max(1, int(getattr(swarm.bus, "max_slabs", 64) or 64))
    for _ in range(max_s):
        cand = swarm._next_slab_id
        swarm._next_slab_id = 1 if cand >= max_s else (cand + 1)
        if cand not in swarm.bus.slabs:
            return cand
    raise RuntimeError("No free slab_id slots available on PmtpShmBus")


def _evict_oldest_slab_if_needed(swarm: EverydayMvmSwarm) -> None:
    while len(_SLAB_METADATA) >= MAX_ACTIVE_SLABS:
        old_id, _ = _SLAB_METADATA.popitem(last=False)
        info = swarm.bus.slabs.pop(old_id, None)
        if info is not None:
            try:
                info["shm"].close()
                info["shm"].unlink()
            except OSError:
                pass


def _sanitize_text(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("Input must be a UTF-8 string")
    if len(raw.encode("utf-8")) > MAX_INPUT_BYTES:
        raise ValueError(f"Input exceeds {MAX_INPUT_BYTES} byte limit")
    if "\ud800" <= max(raw, default="\x00") <= "\udfff":
        # Detectar surrogates inválidos antes de codificar
        raw.encode("utf-8", errors="strict")
    norm = unicodedata.normalize("NFKC", raw.replace("\x00", ""))
    cleaned = "".join(
        ch for ch in norm
        if ch in ("\n", "\r", "\t") or (ord(ch) >= 32 and unicodedata.category(ch) != "Cf")
    )
    cleaned = re.sub(r"<!--.*?-->", " ", cleaned, flags=re.DOTALL)
    return cleaned


def _is_allowed_embed_url(url: str) -> bool:
    """Allow only HTTPS endpoints or HTTP targeting loopback/RFC1918 private LAN (anti-SSRF)."""
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if scheme == "https":
        return True
    if scheme != "http":
        return False
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
        return (ip.is_loopback or ip.is_private) and not ip.is_link_local and not ip.is_multicast
    except ValueError:
        return False


def _fetch_nomic_embedding(prompt: str, timeout: float = 1.5) -> Optional[np.ndarray]:
    """Request normalized embedding from ALADIN Ollama nomic-embed-text; fail-safe None if unreachable or blocked."""
    embed_url = os.environ.get("ALADIN_OLLAMA_EMBED_URL", ALADIN_OLLAMA_EMBED_URL)
    if not _is_allowed_embed_url(embed_url):
        return None
    try:
        req = urllib.request.Request(
            embed_url,
            data=json.dumps({"model": MVM_EMBED_MODEL, "prompt": prompt}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _build_no_redirect_opener().open(req, timeout=timeout) as resp:
            payload = _read_bounded_http_json(resp, max_bytes=256 * 1024)
        emb = payload.get("embedding")
        if not isinstance(emb, list) or not emb:
            return None
        vec = np.asarray(emb, dtype=np.float64)
        norm = float(np.linalg.norm(vec))
        if not math.isfinite(norm) or norm == 0.0:
            return None
        return vec / norm
    except Exception:
        return None


def _infer_mvm_semantic_fallback(text: str, min_similarity: float = 0.52) -> Optional[Tuple[str, float]]:
    """
    Semantic embedding fallback via nomic-embed-text:latest (ALADIN, $0 USD)
    when keyword routing yields 0 hits on natural prose.
    """
    if len(_SEMANTIC_CENTROID_CACHE) < len(EVERYDAY_MVM_SPECS):
        for spec in EVERYDAY_MVM_SPECS:
            if spec.mvm_id in _SEMANTIC_CENTROID_CACHE:
                continue
            desc = (
                f"search_document: {spec.role} {spec.domain} "
                f"{' '.join(spec.routing_keywords)} {' '.join(spec.labels)}"
            )
            cent = _fetch_nomic_embedding(desc, timeout=2.0)
            if cent is None:
                return None
            _SEMANTIC_CENTROID_CACHE[spec.mvm_id] = cent

    q_vec = _fetch_nomic_embedding(f"search_query: {text[:2000]}", timeout=1.5)
    if q_vec is None:
        return None

    best_id: Optional[str] = None
    best_sim = -1.0
    for spec in EVERYDAY_MVM_SPECS:
        cent = _SEMANTIC_CENTROID_CACHE.get(spec.mvm_id)
        if cent is None or cent.shape != q_vec.shape:
            continue
        sim = float(np.dot(q_vec, cent))
        if sim > best_sim:
            best_sim = sim
            best_id = spec.mvm_id

    if best_id is not None and best_sim >= min_similarity:
        return best_id, best_sim
    return None


def _infer_mvm_id_from_text(
    text: str,
    default_id: str = "MVM-06",
    strict_routing: bool = False,
    semantic_fallback: Optional[bool] = None,
) -> Tuple[str, str, int]:
    """
    Ruteo determinista derivado EXCLUSIVAMENTE de `EVERYDAY_MVM_SPECS`
    (única fuente de verdad para mvm_id, role, domain y routing_keywords).
    Con fallback semántico opt-in vía ALADIN `nomic-embed-text:latest` para prosa sin keywords.
    """
    low = unicodedata.normalize("NFKC", text).lower()
    best_id = default_id
    best_hits = 0
    tied = False
    for spec in EVERYDAY_MVM_SPECS:
        hits = sum(1 for kw in spec.routing_keywords if kw in low)
        if hits > best_hits:
            best_hits = hits
            best_id = spec.mvm_id
            tied = False
        elif hits > 0 and hits == best_hits:
            tied = True

    if best_hits == 0:
        use_semantic = (
            bool(semantic_fallback)
            if semantic_fallback is not None
            else (os.environ.get("MVM_SEMANTIC_FALLBACK", "0") == "1")
        )
        if use_semantic:
            sem_hit = _infer_mvm_semantic_fallback(text)
            if sem_hit is not None:
                return sem_hit[0], "aladin_nomic_embed", 0
        if strict_routing:
            raise ValueError("Unrouted input: zero domain keywords matched under strict_routing=True")
        return default_id, "default_fallback", 0
    if tied and strict_routing:
        raise ValueError("Ambiguous input: tied keyword score across multiple MVMs under strict_routing=True")
    return best_id, ("keyword_tie_first" if tied else "keyword_match"), best_hits


def _markdown_to_edge_features(md_text: str, dim_d: int, rank_k: int) -> Tuple[np.ndarray, Dict[str, Any], str]:
    clean = _sanitize_text(md_text)
    prov_sha256 = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    lines = clean.splitlines()
    in_frontmatter = False
    has_frontmatter = False
    headings: List[int] = []
    bullets = 0
    tasks_done = 0
    tasks_open = 0
    code_blocks = 0
    table_rows = 0
    in_code = False
    nums: List[float] = []
    body_tokens: List[str] = []

    for idx, ln in enumerate(lines):
        s = ln.strip()
        if idx == 0 and s == "---":
            in_frontmatter = True
            has_frontmatter = True
            continue
        if in_frontmatter:
            if s == "---":
                in_frontmatter = False
            continue
        if s.startswith("```") or s.startswith("~~~"):
            in_code = not in_code
            if in_code:
                code_blocks += 1
            continue
        if in_code:
            continue
        m_h = re.match(r"^(#{1,6})\s+(.+)$", s)
        if m_h:
            headings.append(len(m_h.group(1)))
        if re.match(r"^[-*+]\s+\[[xX]\]", s):
            tasks_done += 1
        elif re.match(r"^[-*+]\s+\[\s\]", s):
            tasks_open += 1
        elif re.match(r"^[-*+]\s+", s):
            bullets += 1
        if s.startswith("|") and s.endswith("|"):
            table_rows += 1
        for num_m in re.finditer(r"(?<![A-Za-z0-9_])-?\d+(?:\.\d+)?(?![A-Za-z0-9_])", s):
            try:
                v = float(num_m.group(0))
                if math.isfinite(v):
                    nums.append(math.tanh(v / 1000.0))
            except ValueError:
                pass
        body_tokens.extend(re.findall(r"[a-zA-Z0-9_]{2,24}", s.lower())[:32])

    summary = {
        "lines": len(lines),
        "headings": len(headings),
        "bullets": bullets,
        "tasks_done": tasks_done,
        "tasks_open": tasks_open,
        "code_blocks": code_blocks,
        "table_rows": table_rows,
        "numeric_count": len(nums),
        "has_frontmatter": has_frontmatter,
        "input_sha256": prov_sha256[:16],
    }

    mat = np.zeros((dim_d, rank_k), dtype=np.float64)
    seed = int.from_bytes(hashlib.blake2s(prov_sha256.encode("utf-8"), digest_size=16).digest(), "little")
    rng = np.random.default_rng(seed)
    mat += 1e-3 * rng.standard_normal((dim_d, rank_k))

    structural_vec = [
        len(lines) / 100.0,
        len(headings) / 10.0,
        (sum(headings) / max(1, len(headings))) / 6.0,
        bullets / 20.0,
        tasks_done / 10.0,
        tasks_open / 10.0,
        code_blocks / 10.0,
        table_rows / 20.0,
        len(nums) / 20.0,
    ]
    for i, val in enumerate(structural_vec):
        mat[i % dim_d, 0] += val
    for j, nv in enumerate(nums[:dim_d]):
        mat[j % dim_d, 1 % rank_k] += nv
    for tok in body_tokens[:512]:
        h = int.from_bytes(hashlib.blake2s(tok.encode("utf-8"), digest_size=8).digest(), "little")
        r = h % dim_d
        c = 2 % rank_k if rank_k > 2 else 0
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        mat[r, c] += sign * 0.15
    for k_col in range(rank_k):
        mat[k_col % dim_d, k_col] += 0.5

    q_mat, _ = safe_polar_project_fp64(mat)
    return q_mat, summary, prov_sha256


def _strict_json_loads(clean_str: str) -> Any:
    def _reject_const(arg: str) -> Any:
        raise ValueError(f"Invalid non-standard JSON constant rejected: {arg}")

    def _reject_dup_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in pairs:
            if not isinstance(k, str):
                raise ValueError("Non-string JSON object key rejected")
            if k in out:
                raise ValueError(f"Duplicate JSON key '{k}' rejected fail-closed")
            out[k] = v
        return out

    return json.loads(clean_str, parse_constant=_reject_const, object_pairs_hook=_reject_dup_keys)


def _json_to_edge_features(payload: Any, dim_d: int, rank_k: int) -> Tuple[np.ndarray, Dict[str, Any], str]:
    if isinstance(payload, str):
        clean_str = _sanitize_text(payload)
        obj = _strict_json_loads(clean_str)
    elif isinstance(payload, (dict, list)):
        obj = payload
    else:
        raise ValueError(f"Expected JSON string, dict, or list; got {type(payload).__name__}")

    if isinstance(obj, dict) and not obj:
        raise ValueError("Empty JSON object rejected fail-closed")
    if isinstance(obj, list) and not obj:
        raise ValueError("Empty JSON list rejected fail-closed")

    node_count = 0
    stack: List[Tuple[Any, int]] = [(obj, 0)]
    key_names: List[str] = []
    while stack:
        cur, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            raise ValueError(f"JSON nesting depth exceeds {MAX_JSON_DEPTH}")
        node_count += 1
        if node_count > MAX_JSON_NODES:
            raise ValueError(f"JSON node count exceeds {MAX_JSON_NODES}")
        if isinstance(cur, dict):
            for k in cur.keys():
                if not isinstance(k, str):
                    raise ValueError(f"Non-string JSON key {type(k).__name__} rejected")
            for k in sorted(cur.keys()):
                key_names.append(k)
                stack.append((cur[k], depth + 1))
        elif isinstance(cur, list):
            for item in cur:
                stack.append((item, depth + 1))

    # Validación canónica fail-closed SIN `except Exception` que disfrace errores como texto
    feats = extract_typed_features(obj)
    q_mat, _ = duck_coerce_to_stiefel(obj, dim_d=dim_d, rank_k=rank_k, seed_salt="json_edge_v2")
    canonical_bytes = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(canonical_bytes) > MAX_INPUT_BYTES:
        raise ValueError(f"Canonical JSON exceeds {MAX_INPUT_BYTES} byte limit")
    prov_sha256 = hashlib.sha256(canonical_bytes).hexdigest()

    summary = {
        "json_nodes": node_count,
        "numeric_leaves": len(feats.numeric_leaves),
        "label_sideband_fields": len(feats.label_sideband),
        "top_keys": key_names[:16],
        "input_sha256": prov_sha256[:16],
    }
    return q_mat, summary, prov_sha256


def _verify_mth_ast_compilable(source: str) -> bool:
    try:
        tokens = mthc.Lexer(source, "<gate1_check>").tokenize()
        ast = mthc.Parser(tokens, "<gate1_check>").parse_program()
        return len(ast.children) > 0
    except Exception:
        return False


def _execute_mvm_pipeline(
    edge_mat: np.ndarray,
    mvm_id: str,
    mode: str = "duck",
    emit_slab: bool = True,
    routed_by: str = "explicit",
    keyword_hits: int = 0,
    input_sha256: str = "",
) -> Dict[str, Any]:
    swarm = _get_swarm()
    if mvm_id not in swarm.specs:
        raise ValueError(f"Unknown MVM ID: {mvm_id}")
    spec = swarm.specs[mvm_id]
    mth_ast_ok = _verify_mth_ast_compilable(spec.mth_program)
    if not mth_ast_ok:
        return {"status": "REJECTED", "exit_code": 1, "reason": "INVALID_MTH_AST"}

    if mode == "duck":
        vm = _get_duck_vm()
        regs, vm_rcpt = vm.eval_mth(
            spec.mth_program,
            initial_slabs={"0x0": edge_mat},
            default_d=spec.dim_d,
            default_k=spec.rank_k,
            required_output_reg=spec.output_reg,
        )
        out_mat = regs[vm._reg_key(spec.output_reg)]
        exec_info = {
            "execution_mode": vm_rcpt.mode,
            "output_reg": spec.output_reg,
            "opcodes_executed": vm_rcpt.opcodes_executed,
            "halt_reached": vm_rcpt.halt_reached,
            "max_stiefel_defect": vm_rcpt.max_stiefel_defect,
            "neumaier_checksum": vm_rcpt.neumaier_checksum,
            "vm_latency_ms": vm_rcpt.latency_ms,
        }
        mathesis_exit = 0 if (vm_rcpt.status == "PASS" and vm_rcpt.halt_reached) else 1
    elif mode == "aot":
        out_mat, rcpt = swarm.relay_vector_slab(mvm_id, edge_mat, reference=edge_mat, mode="basis_fixed")
        tok = _mint_slab_token(rcpt.slab_id, mvm_id, (spec.dim_d, spec.rank_k)) if rcpt.slab_id >= 0 else None
        if rcpt.slab_id >= 0:
            _SLAB_METADATA[rcpt.slab_id] = {
                "shape": (spec.dim_d, spec.rank_k),
                "mvm_id": mvm_id,
                "slab_token": tok,
            }
        return {
            "status": "OK" if rcpt.admitted else "REJECTED",
            "exit_code": rcpt.mathesis_exit_code,
            "mvm_id": mvm_id,
            "role": spec.role,
            "domain": spec.domain,
            "routed_by": routed_by,
            "keyword_hits": keyword_hits,
            "slab_id": rcpt.slab_id,
            "slab_token": tok,
            "stiefel_defect": rcpt.stiefel_defect,
            "decision_label": rcpt.decision_label,
            "confidence": rcpt.confidence,
            "inter_mvm_tokens": 0,
            "execution_mode": "AOT_NATIVE",
            "input_sha256": input_sha256[:16] if input_sha256 else None,
            "mth_program_sha256": hashlib.sha256(spec.mth_program.encode("utf-8")).hexdigest()[:16],
        }
    else:
        raise ValueError(f"Unsupported mode '{mode}' (expected 'duck' or 'aot')")

    # Clasificación geométrica pura en St(k, D) frente a bases ortonormales prototipo
    scores = []
    protos = []
    for idx in range(len(spec.labels)):
        proto = _prototype_basis(spec, idx)
        protos.append(proto)
        scores.append(float(np.linalg.norm(proto.T @ out_mat, ord="fro") / math.sqrt(spec.rank_k)))
    best_idx = int(np.argmax(scores))

    # Compuerta de Admisibilidad independiente sobre el tensor de salida real (`out_mat`)
    # Gate 1 (.mth AST válido + finito) + Gate 2 (X^T X = I_k exacto) + telemetría Gate 3 contra prototipo ganador
    gate_verdict = swarm.gate.evaluate(
        out_mat,
        reference=protos[best_idx],
        mode="grassmann_quotient",
        mth_compilable=mth_ast_ok,
    )
    if not (gate_verdict.gate1_compilable and gate_verdict.gate2_stiefel_valid):
        return {
            "status": "REJECTED",
            "exit_code": 1,
            "reason": gate_verdict.reason,
            "stiefel_defect": gate_verdict.stiefel_defect,
        }

    slab_id = -1
    slab_token = None
    if emit_slab:
        _evict_oldest_slab_if_needed(swarm)
        slab_id = _allocate_next_slab_id(swarm)
        flat = np.ascontiguousarray(out_mat.ravel(), dtype=np.float64)
        swarm.bus.allocate_tensor_slab(slab_id=slab_id, num_elements=flat.size, dtype=np.float64)
        if not swarm.bus.publish_snapshot_atomic(slab_id=slab_id, data=flat):
            raise RuntimeError(f"Failed publishing atomic snapshot to slab_id={slab_id}")
        slab_token = _mint_slab_token(slab_id, mvm_id, out_mat.shape)
        _SLAB_METADATA[slab_id] = {
            "shape": out_mat.shape,
            "mvm_id": mvm_id,
            "slab_token": slab_token,
            "input_sha256": input_sha256[:16] if input_sha256 else None,
        }

    return {
        "status": "OK",
        "exit_code": mathesis_exit,
        "mvm_id": mvm_id,
        "role": spec.role,
        "domain": spec.domain,
        "routed_by": routed_by,
        "keyword_hits": keyword_hits,
        "slab_id": slab_id,
        "slab_token": slab_token,
        "tensor_shape": list(out_mat.shape),
        "stiefel_defect": max(exec_info["max_stiefel_defect"], gate_verdict.stiefel_defect),
        "prototype_grassmann_distance": round(gate_verdict.grassmann_distance, 6),
        "decision_label": spec.labels[best_idx],
        "confidence": round(scores[best_idx], 6),
        "inter_mvm_tokens": 0,
        "input_sha256": input_sha256[:16] if input_sha256 else None,
        "mth_program": spec.mth_program,
        "mth_program_sha256": hashlib.sha256(spec.mth_program.encode("utf-8")).hexdigest()[:16],
        "duck_vm": exec_info,
    }


def tool_mvm_ingest_md(args: dict) -> dict:
    md_text = args.get("markdown_text")
    if not isinstance(md_text, str) or not md_text.strip():
        return {"status": "ERROR", "exit_code": 1, "error": "markdown_text (non-empty string) required"}
    mode = str(args.get("mode", "duck")).lower()
    emit_slab = bool(args.get("emit_slab", True))
    strict_routing = bool(args.get("strict_routing", False))
    semantic_fallback = args.get("semantic_fallback")
    req_mvm = str(args.get("mvm_id", "auto"))
    if req_mvm == "auto":
        mvm_id, routed_by, hits = _infer_mvm_id_from_text(
            md_text,
            default_id="MVM-04",
            strict_routing=strict_routing,
            semantic_fallback=(bool(semantic_fallback) if semantic_fallback is not None else None),
        )
    else:
        mvm_id, routed_by, hits = req_mvm, "explicit", 0
    swarm = _get_swarm()
    if mvm_id not in swarm.specs:
        return {"status": "ERROR", "exit_code": 1, "error": f"Unknown mvm_id '{mvm_id}'"}
    spec = swarm.specs[mvm_id]
    edge_mat, struct_summary, prov_sha = _markdown_to_edge_features(md_text, dim_d=spec.dim_d, rank_k=spec.rank_k)
    res = _execute_mvm_pipeline(
        edge_mat,
        mvm_id=mvm_id,
        mode=mode,
        emit_slab=emit_slab,
        routed_by=routed_by,
        keyword_hits=hits,
        input_sha256=prov_sha,
    )
    res["input_format"] = "markdown"
    res["structure_summary"] = struct_summary
    return res


def tool_mvm_ingest_json(args: dict) -> dict:
    payload = args.get("json_payload")
    if payload is None:
        return {"status": "ERROR", "exit_code": 1, "error": "json_payload required"}
    mode = str(args.get("mode", "duck")).lower()
    emit_slab = bool(args.get("emit_slab", True))
    strict_routing = bool(args.get("strict_routing", False))
    raw_txt = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    req_mvm = str(args.get("mvm_id", "auto"))
    if req_mvm == "auto":
        mvm_id, routed_by, hits = _infer_mvm_id_from_text(raw_txt, default_id="MVM-06", strict_routing=strict_routing)
    else:
        mvm_id, routed_by, hits = req_mvm, "explicit", 0
    swarm = _get_swarm()
    if mvm_id not in swarm.specs:
        return {"status": "ERROR", "exit_code": 1, "error": f"Unknown mvm_id '{mvm_id}'"}
    spec = swarm.specs[mvm_id]
    edge_mat, struct_summary, prov_sha = _json_to_edge_features(payload, dim_d=spec.dim_d, rank_k=spec.rank_k)
    res = _execute_mvm_pipeline(
        edge_mat,
        mvm_id=mvm_id,
        mode=mode,
        emit_slab=emit_slab,
        routed_by=routed_by,
        keyword_hits=hits,
        input_sha256=prov_sha,
    )
    res["input_format"] = "json"
    res["structure_summary"] = struct_summary
    return res


def tool_mvm_duck_eval_mth(args: dict) -> dict:
    source_code = args.get("source_code")
    if not isinstance(source_code, str) or not source_code.strip():
        return {"status": "ERROR", "exit_code": 1, "error": "source_code (.mth) required"}
    slabs_arg = args.get("slabs")
    raw_d = args.get("default_d", 64)
    raw_k = args.get("default_k", 4)
    if isinstance(raw_d, bool) or isinstance(raw_k, bool):
        return {"status": "ERROR", "exit_code": 1, "error": "default_d and default_k must be integers"}
    try:
        default_d = int(raw_d)
        default_k = int(raw_k)
    except (TypeError, ValueError):
        return {"status": "ERROR", "exit_code": 1, "error": "default_d and default_k must be integers"}
    if default_d < 1 or default_k < 1 or default_k > default_d or default_d > 4096 or (default_d * default_k) > 4_194_304:
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": f"Invalid St(k, D) bounds: D={default_d}, k={default_k} (requires 1 <= k <= D <= 4096, D*k <= 4194304)",
        }
    raw_max_steps = args.get("max_steps", 128)
    if isinstance(raw_max_steps, bool) or not isinstance(raw_max_steps, int) or raw_max_steps < 1:
        return {"status": "ERROR", "exit_code": 1, "error": "max_steps must be a positive integer <= 256"}
    max_steps = min(raw_max_steps, 256)
    req_out = args.get("required_output_reg")
    vm = MathesisDuckVM(max_steps=max_steps)
    _regs, rcpt = vm.eval_mth(
        source_code,
        initial_slabs=slabs_arg,
        default_d=default_d,
        default_k=default_k,
        required_output_reg=req_out,
    )
    return {
        "status": rcpt.status,
        "exit_code": 0,
        "mode": rcpt.mode,
        "opcodes_executed": rcpt.opcodes_executed,
        "halt_reached": rcpt.halt_reached,
        "max_stiefel_defect": rcpt.max_stiefel_defect,
        "neumaier_checksum": rcpt.neumaier_checksum,
        "register_shapes": {k: list(v) for k, v in rcpt.register_shapes.items()},
        "falsum_triggered": rcpt.falsum_triggered,
        "label_sideband_count": rcpt.label_sideband_count,
        "latency_ms": rcpt.latency_ms,
        "trace": rcpt.trace,
    }


def tool_mvm_relay_slab(args: dict) -> dict:
    mvm_id = str(args.get("mvm_id", ""))
    slab_in = int(args.get("slab_id_in", -1))
    slab_token = args.get("slab_token")
    mode = str(args.get("mode", "duck")).lower()
    swarm = _get_swarm()
    if mvm_id not in swarm.specs:
        return {"status": "ERROR", "exit_code": 1, "error": f"Unknown mvm_id '{mvm_id}'"}
    try:
        arr, meta = _read_slab_tensor(swarm, slab_in, slab_token)
    except (KeyError, PermissionError) as exc:
        return {"status": "ERROR", "exit_code": 1, "error": str(exc)}
    return _execute_mvm_pipeline(
        arr,
        mvm_id=mvm_id,
        mode=mode,
        emit_slab=True,
        routed_by="slab_relay",
        input_sha256=meta.get("input_sha256") or "",
    )


def tool_mvm_sgtp_safety_relay(args: dict) -> dict:
    """
    Evalúa SpeculativeSafetyGate (Gates 1-3 + riesgo), codifica paquete diferencial
    tangente SGTP sin deriva en St(k, D) y opcionalmente despacha el puntero SLAB_ID
    autenticado vía BLAKE2s al nodo ALADIN:9999 (Ghost Protocol: 0 tokens de tensor).
    """
    slab_in = int(args.get("slab_id_in", -1))
    slab_token = args.get("slab_token")
    action_name = str(args.get("action_name", "mvm_slab_relay"))
    human_approved = bool(args.get("human_approved", False))
    use_sgtp = bool(args.get("use_sgtp", True))
    force_keyframe = bool(args.get("force_keyframe", False))
    aladin_relay = bool(args.get("aladin_relay", False))
    aladin_host = args.get("aladin_host")
    aladin_port = int(args.get("aladin_port", 9999))
    alignment_mode = str(args.get("alignment_mode", "grassmann_quotient"))

    swarm = _get_swarm()
    try:
        explicit_risk = _parse_risk_class(args.get("explicit_risk"))
        arr, meta = _read_slab_tensor(swarm, slab_in, slab_token)
    except (KeyError, PermissionError, ValueError) as exc:
        return {"status": "ERROR", "exit_code": 1, "error": str(exc)}

    gate = _get_safety_gate()
    ticket = gate.submit_speculative(
        action_name=action_name,
        state_tensor=arr,
        reference_subspace=arr,
        explicit_risk=explicit_risk,
        alignment_mode=alignment_mode,
    )
    try:
        verdict = gate.await_commit(ticket, human_approved=human_approved)
    except SafetyCommitBlockedError as exc:
        return {
            "status": "BLOCKED",
            "exit_code": 1,
            "slab_id": slab_in,
            "action_name": action_name,
            "error": str(exc),
        }

    result: Dict[str, Any] = {
        "status": "OK",
        "exit_code": 0,
        "slab_id": slab_in,
        "mvm_id": meta.get("mvm_id"),
        "action_name": verdict.action_name,
        "risk_class": verdict.risk_class.name,
        "requires_human_approval": verdict.requires_human_approval,
        "stiefel_defect": verdict.admissibility.stiefel_defect,
        "grassmann_distance": round(float(verdict.admissibility.grassmann_distance), 6),
        "inter_mvm_tokens": 0,
    }

    decoded_frame = None
    sgtp_packet = None
    if use_sgtp:
        enc, dec = _get_sgtp_pair()
        sgtp_packet = enc.encode(arr, force_keyframe=force_keyframe)
        decoded_frame = dec.decode(sgtp_packet)
        result["sgtp"] = {
            "seq": decoded_frame.seq,
            "frame_kind": decoded_frame.frame_kind,
            "wire_nbytes": decoded_frame.wire_nbytes,
            "dense_nbytes": decoded_frame.dense_nbytes,
            "compression_ratio": round(float(decoded_frame.compression_ratio), 4),
            "stiefel_defect": decoded_frame.stiefel_defect,
            "packet_sha256_16": hashlib.sha256(sgtp_packet).hexdigest()[:16],
        }

    if aladin_relay:
        client = AladinTelepathyClient(host=aladin_host, port=aladin_port)
        if use_sgtp and decoded_frame is not None:
            sent = client.send_sgtp_ptr(
                slab_id=slab_in,
                frame=decoded_frame,
                sgtp_packet=sgtp_packet,
                extra_meta={"action": action_name[:48], "risk": verdict.risk_class.name},
            )
        else:
            sent, _ = client.send_gated_slab_ptr(
                slab_id=slab_in,
                action_name=action_name,
                state_tensor=arr,
                reference_subspace=arr,
                safety_gate=gate,
                explicit_risk=explicit_risk,
                human_approved=human_approved,
                alignment_mode=alignment_mode,
            )
        result["aladin_sent"] = bool(sent)
        result["aladin_endpoint"] = f"{client.host}:{client.port}"

    return result


def tool_mvm_list_specs(args: dict) -> dict:
    return {
        "status": "OK",
        "exit_code": 0,
        "mvms": [
            {
                "mvm_id": s.mvm_id,
                "role": s.role,
                "domain": s.domain,
                "dim_d": s.dim_d,
                "rank_k": s.rank_k,
                "output_reg": s.output_reg,
                "routing_keywords": list(s.routing_keywords),
                "labels": list(s.labels),
            }
            for s in EVERYDAY_MVM_SPECS
        ],
    }


MCP_TOOLS = [
    {
        "name": "mvm_ingest_md",
        "description": "Transforma un documento Markdown (.md) en características estructurales con procedencia SHA-256, ejecuta el MVM en tiempo real sin compilar vía MathesisDuckVM (.mth) y publica el tensor St(k,D) en PmtpShmBus retornando solo SLAB_ID, capability slab_token y recibo verificado.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "markdown_text": {"type": "string", "description": "Contenido Markdown a transducir en la frontera humana"},
                "mvm_id": {"type": "string", "default": "auto", "description": "ID MVM ('MVM-01'..'MVM-10' o 'auto')"},
                "mode": {"type": "string", "enum": ["duck", "aot"], "default": "duck", "description": "'duck' (tiempo real sin compilar) o 'aot' (binario nativo)"},
                "emit_slab": {"type": "boolean", "default": True},
                "strict_routing": {"type": "boolean", "default": False},
                "semantic_fallback": {"type": "boolean", "default": False, "description": "Si es True y no hay keywords, usa nomic-embed-text:latest en ALADIN"}
            },
            "required": ["markdown_text"]
        }
    },
    {
        "name": "mvm_ingest_json",
        "description": "Transforma un payload JSON estricto (sin claves duplicadas, bool, None ni enteros > 2^53) en matriz St(k,D) mediante coerción geométrica fail-closed, ejecuta el MVM vía MathesisDuckVM sin compilar y publica SLAB_ID + slab_token en PmtpShmBus.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "json_payload": {"description": "Objeto/lista JSON o string JSON válido con hojas numéricas"},
                "mvm_id": {"type": "string", "default": "auto"},
                "mode": {"type": "string", "enum": ["duck", "aot"], "default": "duck"},
                "emit_slab": {"type": "boolean", "default": True},
                "strict_routing": {"type": "boolean", "default": False},
                "semantic_fallback": {"type": "boolean", "default": False, "description": "Si es True y no hay keywords, usa nomic-embed-text:latest en ALADIN"}
            },
            "required": ["json_payload"]
        }
    },
    {
        "name": "mvm_duck_eval_mth",
        "description": "Intérprete duck-typed en tiempo real para Mathesis (.mth) sin compilación AOT, manejado por MVM sobre slabs polimórficos verificados.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_code": {"type": "string", "description": "Código fuente Mathesis (.mth)"},
                "slabs": {"type": "object", "description": "Slabs iniciales indexados por registro ('0x0', '0x1', ...)"},
                "default_d": {"type": "integer", "default": 64},
                "default_k": {"type": "integer", "default": 4},
                "max_steps": {"type": "integer", "default": 128},
                "required_output_reg": {"type": "string"}
            },
            "required": ["source_code"]
        }
    },
    {
        "name": "mvm_relay_slab",
        "description": "Releva un SLAB_ID residente en PmtpShmBus hacia otro MVM verificando slab_token (0 tokens de texto entre agentes).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mvm_id": {"type": "string"},
                "slab_id_in": {"type": "integer"},
                "slab_token": {"type": "string"},
                "mode": {"type": "string", "enum": ["duck", "aot"], "default": "duck"}
            },
            "required": ["mvm_id", "slab_id_in"]
        }
    },
    {
        "name": "mvm_sgtp_safety_relay",
        "description": "Evalúa SpeculativeSafetyGate (Gates 1-3 + riesgo), codifica el tensor St(k,D) vía transporte diferencial tangente SGTP sin deriva y opcionalmente despacha SLAB_ID+telemetría a ALADIN:9999.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "slab_id_in": {"type": "integer"},
                "slab_token": {"type": "string"},
                "action_name": {"type": "string", "default": "mvm_slab_relay"},
                "explicit_risk": {"type": "string", "enum": list(ActionRiskClass.__members__.keys())},
                "human_approved": {"type": "boolean", "default": False},
                "use_sgtp": {"type": "boolean", "default": True},
                "force_keyframe": {"type": "boolean", "default": False},
                "aladin_relay": {"type": "boolean", "default": False},
                "aladin_host": {"type": "string"},
                "aladin_port": {"type": "integer", "default": 9999},
                "alignment_mode": {"type": "string", "default": "grassmann_quotient"}
            },
            "required": ["slab_id_in", "slab_token"]
        }
    },
    {
        "name": "mvm_list_specs",
        "description": "Lista el registro canónico único de los 10 MVMs cotidianos (MVM-01..MVM-10).",
        "inputSchema": {"type": "object", "properties": {}}
    }
]


def send_jsonrpc_response(req_id: Any, result: Any = None, error: Any = None) -> None:
    msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    _REAL_STDOUT.write(json.dumps(msg, ensure_ascii=False) + "\n")
    _REAL_STDOUT.flush()


def handle_request(req: dict) -> None:
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
        req_id_err = req.get("id") if isinstance(req, dict) else None
        if isinstance(req_id_err, bool) or not isinstance(req_id_err, (str, int, type(None))):
            req_id_err = None
        send_jsonrpc_response(req_id_err, error={"code": -32600, "message": "Invalid Request: requires JSON-RPC 2.0 object"})
        return
    req_id = req.get("id")
    if isinstance(req_id, bool) or not isinstance(req_id, (str, int, type(None))):
        send_jsonrpc_response(None, error={"code": -32600, "message": "Invalid Request: invalid id"})
        return
    method = req.get("method")
    if not isinstance(method, str) or not method:
        send_jsonrpc_response(req_id, error={"code": -32600, "message": "Invalid Request: method must be non-empty string"})
        return
    raw_params = req.get("params")
    if raw_params is None:
        params: Dict[str, Any] = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        if req_id is not None:
            send_jsonrpc_response(req_id, error={"code": -32602, "message": "Invalid params: must be an object"})
        return
    if req_id is None:
        return

    if method == "initialize":
        send_jsonrpc_response(req_id, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "everyday-mvm-mcp", "version": "1.1.0"},
        })
    elif method == "ping":
        send_jsonrpc_response(req_id, {})
    elif method == "tools/list":
        send_jsonrpc_response(req_id, {"tools": MCP_TOOLS})
    elif method == "tools/call":
        name = params.get("name")
        raw_args = params.get("arguments")
        if raw_args is None:
            args: Dict[str, Any] = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            send_jsonrpc_response(req_id, error={"code": -32602, "message": "Invalid params: arguments must be an object"})
            return
        try:
            dispatch = {
                "mvm_ingest_md": tool_mvm_ingest_md,
                "mvm_ingest_json": tool_mvm_ingest_json,
                "mvm_duck_eval_mth": tool_mvm_duck_eval_mth,
                "mvm_relay_slab": tool_mvm_relay_slab,
                "mvm_sgtp_safety_relay": tool_mvm_sgtp_safety_relay,
                "mvm_list_specs": tool_mvm_list_specs,
            }
            if name not in dispatch:
                send_jsonrpc_response(req_id, error={"code": -32601, "message": f"Unknown tool: {name}"})
                return
            res = dispatch[name](args)
            send_jsonrpc_response(req_id, {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "structuredContent": res,
                "isError": res.get("exit_code", 0) != 0,
            })
        except (Exception, ZeroTokenProtocolViolation) as e:
            err_obj = {"status": "ERROR", "exit_code": 1, "error": _redact_secrets(str(e), max_chars=_MAX_MCP_ERROR_CHARS)}
            send_jsonrpc_response(req_id, {
                "content": [{"type": "text", "text": json.dumps(err_obj, ensure_ascii=False)}],
                "structuredContent": err_obj,
                "isError": True,
            })
    else:
        send_jsonrpc_response(req_id, error={"code": -32601, "message": f"Unknown method: {method}"})


MAX_RPC_LINE_BYTES = 1024 * 1024  # 1 MiB cap per JSON-RPC stdio frame


def main() -> None:
    try:
        while True:
            raw_line = sys.stdin.readline(MAX_RPC_LINE_BYTES + 1)
            if not raw_line:
                break
            if len(raw_line) > MAX_RPC_LINE_BYTES and not raw_line.endswith("\n"):
                while True:
                    chunk = sys.stdin.readline(65536)
                    if not chunk or chunk.endswith("\n"):
                        break
                send_jsonrpc_response(
                    None,
                    error={"code": -32600, "message": f"Invalid Request: frame exceeds {MAX_RPC_LINE_BYTES} bytes"},
                )
                continue
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as e:
                safe_err = _redact_secrets(str(e), max_chars=_MAX_MCP_ERROR_CHARS)
                send_jsonrpc_response(None, error={"code": -32700, "message": f"Parse error: {safe_err}"})
                continue
            try:
                handle_request(req)
            except Exception as e:
                sys.stderr.write(f"[MVM-MCP-STDERR] JSON-RPC error: {_redact_secrets(str(e), max_chars=_MAX_MCP_ERROR_CHARS)}\n")
                sys.stderr.flush()
    finally:
        if _SAFETY_GATE is not None:
            _SAFETY_GATE.close()
        if _SWARM is not None:
            _SWARM.close()


if __name__ == "__main__":
    main()
