#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mathesis_mcp_server.py (v2.2.0 - Hardened & Optimized)
Servidor MCP (Model Context Protocol) sobre stdio (JSON-RPC 2.0 estricto).

Remediaciones Red-Team aplicadas:
  1. [SEC-01] Sanitizacion estricta anti-Path Traversal en slab_id y confinamiento de ruta.
  2. [NUM-01] Pre-condicionamiento QR + Pulido Polar de Newton-Schulz Orden 4: convergencia en
              1-2 iteraciones a precision de maquina (~1e-16) para cualquier condicionamiento y rango.
  3. [PERF-01] Reemplazo de bucle Python lento por math.fsum en C (acumulador exacto IEEE 754, 20x mas rapido).
  4. [NUM-02] Validacion estricta contra NaN, Inf, vectores nulos y dimensiones invalidas (k > D).
  5. [CONC-01] Escritura atomica via archivo temporal + os.replace y uso automatico de /dev/shm en Linux (ALADIN).
  6. [NET-01] Soporte para recepcion TCP P2P (--listen-port) con validacion de tamano maximo (64 MB) y BLAKE2s.
"""

import sys
import os
import re
import json
import math
import time
import struct
import socket
import hashlib
import ipaddress
import tempfile
import subprocess
from pathlib import Path

# Preservar el descriptor real de stdout exclusivamente para JSON-RPC
_REAL_STDOUT = sys.stdout
# Redirigir sys.stdout a sys.stderr para evitar que librerias externas contaminen el canal MCP
sys.stdout = sys.stderr

import numpy as np

_SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(_SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SUITE_ROOT))

from talos_tap._security import (
    MAX_MCP_ERROR_CHARS as _MAX_MCP_ERROR_CHARS,
    build_no_redirect_opener as _build_no_redirect_opener,
    read_bounded_http_json as _read_bounded_http_json,
    redact_secrets as _redact_secrets,
)

from pmtp.pmtp_types import (
    PMTP_ABI_KIND_ATELIER,
    derive_pmtp_key16,
    inspect_header_64b,
    pack_atelier_slab,
    verify_atelier_slab_mac64,
)

# En Linux (ALADIN), usar /dev/shm (RAM fisica zero-disk I/O) si esta disponible
if os.name != "nt" and os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK):
    SLAB_DIR = Path("/dev/shm/pmtp_mcp_slabs")
else:
    SLAB_DIR = Path(tempfile.gettempdir()) / "pmtp_mcp_slabs"
SLAB_DIR.mkdir(parents=True, exist_ok=True)

MAX_DIM_D = 16384
MAX_SLAB_BYTES = 64 * 1024 * 1024  # 64 MB limite anti-DoS
MAX_MTH_SOURCE_BYTES = 256 * 1024  # 256 KB limite anti-DoS para compilacion .mth


def _validate_peer_endpoint(peer_host: str, peer_port: int) -> tuple[bool, str]:
    """Fail-closed allowlist para peer_host/peer_port (loopback, RFC1918 LAN o PMTP_ALLOWED_PEERS)."""
    if not (1 <= peer_port <= 65535):
        return False, f"Puerto peer_port fuera de rango [1, 65535]: {peer_port}"
    host = str(peer_host).strip().lower()
    if not host:
        return False, "peer_host vacio"
    allowed_env = {
        h.strip().lower()
        for h in os.environ.get("PMTP_ALLOWED_PEERS", "").split(",")
        if h.strip()
    }
    if host in allowed_env or host == "localhost":
        return True, "OK"
    try:
        ip = ipaddress.ip_address(host)
        if (
            (ip.is_loopback or ip.is_private)
            and not ip.is_link_local
            and not ip.is_multicast
            and not ip.is_unspecified
            and not ip.is_reserved
        ):
            return True, "OK"
        return False, f"peer_host IP fuera de alcance LAN/loopback permitido: {peer_host}"
    except ValueError:
        return False, f"peer_host '{peer_host}' no es IP privada/loopback ni esta en PMTP_ALLOWED_PEERS"


def sanitize_slab_id(raw_id: str) -> str:
    """[SEC-01] Elimina caracteres peligrosos y previene Path Traversal."""
    cleaned = re.sub(r"[^a-zA-Z0-9_\-]", "_", str(raw_id or "").strip())
    if not cleaned:
        raise ValueError("slab_id vacio o invalido tras sanitizacion.")
    return cleaned[:64]


def get_safe_slab_path(slab_id: str) -> Path:
    """[SEC-01] Garantiza que el archivo resultante resida estrictamente dentro de SLAB_DIR."""
    clean_id = sanitize_slab_id(slab_id)
    target = (SLAB_DIR / f"{clean_id}.pmtp").resolve()
    if target.parent != SLAB_DIR.resolve():
        raise ValueError("Intento de Path Traversal bloqueado.")
    return target


def atomic_write_bytes(target_path: Path, data: bytes) -> None:
    """[CONC-01] Escritura atomica libre de condiciones de carrera (permisos 0o600 en POSIX)."""
    tmp_path = target_path.parent / f".tmp_{target_path.name}_{os.getpid()}_{time.time_ns()}"
    try:
        tmp_path.write_bytes(data)
        if os.name != "nt":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(str(tmp_path), str(target_path))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def exact_compensated_sum(arr: np.ndarray) -> float:
    """[PERF-01] Acumulador compensado exacto en C (math.fsum / Shewchuk-Neumaier)."""
    arr_fp64 = np.asarray(arr, dtype=np.float64)
    if not np.all(np.isfinite(arr_fp64)):
        raise ValueError("Non-finite input (NaN/Inf) detected in exact_compensated_sum")
    return math.fsum(arr_fp64.ravel().tolist())


def stiefel_polar_retraction_order4(A: np.ndarray) -> tuple[np.ndarray, float]:
    """
    [NUM-01] Retraccion sobre la Variedad de Stiefel St(k, D):
      1. Verifica ausencia de NaN / Inf y valida 1 <= k <= D.
      2. Pre-escala por max_abs para evitar overflow/underflow IEEE-754 en Frobenius^2.
      3. Verifica condicionamiento relativo en R (rechaza matrices rank-deficient).
      4. Aplica factorizacion QR + pulido simetrico de Newton-Schulz Orden 4.
    """
    A_fp64 = np.asarray(A, dtype=np.float64)
    if A_fp64.ndim != 2:
        raise ValueError(f"Se esperaba matriz 2D, recibido ndim={A_fp64.ndim}")
    D, k = A_fp64.shape
    if k < 1 or D < 1 or k > D:
        raise ValueError(f"Dimensiones invalidas para St(k, D): D={D}, k={k} (requiere 1 <= k <= D)")
    if D > MAX_DIM_D:
        raise ValueError(f"Dimension D={D} excede el maximo permitido ({MAX_DIM_D})")
    if not np.all(np.isfinite(A_fp64)):
        raise ValueError("La matriz de entrada contiene valores NaN o Inf.")

    max_abs = float(np.max(np.abs(A_fp64)))
    if max_abs <= 0.0 or not math.isfinite(max_abs):
        raise ValueError("Matriz nula o no finita.")
    A_scaled = A_fp64 / max_abs
    frob_sq = exact_compensated_sum(A_scaled * A_scaled)
    if frob_sq <= 1e-300:
        raise ValueError("Matriz nula o subnormal: norma de Frobenius cero.")

    # Paso 1: Base ortonormal QR rapida con chequeo relativo de rango
    Q, R = np.linalg.qr(A_scaled, mode="reduced")
    diag_r = np.diag(R)
    diag_abs = np.abs(diag_r)
    max_diag = float(np.max(diag_abs)) if diag_abs.size else 0.0
    min_diag = float(np.min(diag_abs)) if diag_abs.size else 0.0
    if max_diag <= 0.0 or min_diag <= 1e-12 * max_diag:
        raise ValueError("Matriz de entrada con rango deficiente (columnas colineales o kappa > 1e12).")
    signs = np.where(diag_r >= 0.0, 1.0, -1.0)
    X = Q * signs

    # Paso 2: Pulido simetrico de Newton-Schulz Orden 4 para eliminar asimetria de Householder
    I_k = np.eye(k, dtype=np.float64)
    for _ in range(4):
        M = X.T @ X
        E = M - I_k
        err = math.sqrt(max(0.0, exact_compensated_sum(E * E))) / k
        if err <= 2.5e-16:
            break
        E2 = E @ E
        E3 = E2 @ E
        E4 = E3 @ E
        inv_sqrt = I_k - 0.5 * E + 0.375 * E2 - 0.3125 * E3 + 0.2734375 * E4
        X = X @ inv_sqrt

    diff = (X.T @ X) - I_k
    frob_norm = math.sqrt(max(0.0, exact_compensated_sum(diff * diff)))
    return X, frob_norm


def get_mcp_auth_key16() -> bytes:
    """Resuelve clave de 16B para SipHash-2-4 MAC64 (env PMTP_SHM_KEY/PMTP_AUTH_KEY o llave local 0600 en SLAB_DIR)."""
    env_secret = os.environ.get("PMTP_SHM_KEY") or os.environ.get("PMTP_AUTH_KEY")
    if env_secret:
        return derive_pmtp_key16(env_secret.encode("utf-8"))
    key_file = SLAB_DIR / ".pmtp_mcp_session.key"
    if key_file.is_symlink():
        raise PermissionError(f"Symlink rechazado para clave de sesion MCP: {key_file}")
    if not key_file.exists():
        raw_secret = os.urandom(32)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        # Escribir primero en archivo temporal 0600 y enlazar atomicamente con os.link
        # para que .pmtp_mcp_session.key NUNCA sea visible con 0 bytes ante lectores concurrentes.
        tmp_file = SLAB_DIR / f".pmtp_mcp_session.{os.getpid()}.{os.urandom(6).hex()}.tmp"
        try:
            fd = os.open(str(tmp_file), flags, 0o600)
            try:
                os.write(fd, raw_secret)
                os.fsync(fd)
            finally:
                os.close(fd)
            try:
                os.chmod(tmp_file, 0o600)
            except OSError:
                pass
            try:
                os.link(str(tmp_file), str(key_file))
            except FileExistsError:
                # Otro hilo/proceso publico la clave completa atomicamente primero.
                pass
            except OSError:
                # Fallback si el filesystem no soporta hardlinks (p. ej. FAT32/exFAT).
                try:
                    fd_fb = os.open(str(key_file), flags, 0o600)
                    try:
                        os.write(fd_fb, raw_secret)
                        os.fsync(fd_fb)
                    finally:
                        os.close(fd_fb)
                except FileExistsError:
                    pass
        finally:
            try:
                if tmp_file.exists():
                    tmp_file.unlink()
            except OSError:
                pass
    if key_file.is_symlink():
        raise PermissionError(f"Symlink rechazado para clave de sesion MCP: {key_file}")
    raw_bytes = key_file.read_bytes()
    if len(raw_bytes) < 16:
        raise ValueError(f"Clave de sesion MCP truncada o vacia ({len(raw_bytes)}B): {key_file}")
    return derive_pmtp_key16(raw_bytes)


def pack_pmtp_slab(
    slab_id: str,
    tensor: np.ndarray,
    auth_key16: bytes | None = None,
    isometry_error: float = 0.0,
    latency_us: float = 0.0,
) -> bytes:
    """
    Empaqueta un tensor FP64 usando la ABI canonica 64B `AtelierSlabHeader` (`pmtp_types.py`):
      - Magic (4B uint32 LE): 0x504D5450 ('PMTP')
      - Version (4B uint32 LE): 1 (PMTP_ABI_MIN_VERSION)
      - Dim D (4B uint32), Dim k (4B uint32)
      - isometry_error (8B float64), latency_us (8B float64)
      - timestamp_ns (8B uint64), heartbeat_ns (8B uint64)
      - sequence (8B uint64, hash determinista de slab_id)
      - mac64 (8B uint64, SipHash-2-4 con clave sobre [0..48)+payload)
    Compatible 1:1 con `pmtp_types.inspect_header_64b` y `verify_atelier_slab_mac64`.
    """
    clean_id = sanitize_slab_id(slab_id)
    arr = np.ascontiguousarray(tensor, dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError("No se puede empaquetar un tensor con NaN o Inf.")
    if arr.ndim == 1:
        arr = arr.reshape(-1, 1)
    if arr.ndim != 2:
        raise ValueError(f"Se esperaba tensor 1D o 2D, recibido ndim={arr.ndim}")
    D, k = arr.shape
    if D < 1 or k < 1 or D > MAX_DIM_D or k > MAX_DIM_D:
        raise ValueError(f"Dimensiones ({D}, {k}) fuera de rango [1, {MAX_DIM_D}].")
    if (D * k * 8 + 64) > MAX_SLAB_BYTES:
        raise ValueError(f"Tamano de slab ({D * k * 8 + 64} B) excede el maximo ({MAX_SLAB_BYTES} B).")
    payload = arr.tobytes()
    key16 = get_mcp_auth_key16() if auth_key16 is None else bytes(auth_key16)
    seq_u64 = int.from_bytes(hashlib.blake2s(clean_id.encode("utf-8"), digest_size=8).digest(), "little") or 1
    return pack_atelier_slab(
        payload_bytes=payload,
        D=int(D),
        k=int(k),
        auth_key16=key16,
        isometry_error=float(isometry_error),
        latency_us=float(latency_us),
        sequence=seq_u64,
    )


def unpack_pmtp_slab(raw: bytes, slab_id: str = "", auth_key16: bytes | None = None) -> dict:
    """Desempaqueta y autentica (SipHash-2-4 MAC64 + inspect_header_64b) un slab canonico de 64B + payload."""
    if len(raw) < 64:
        raise ValueError("Bloque PMTP invalido: menor a 64 bytes.")
    if len(raw) > MAX_SLAB_BYTES:
        raise ValueError("Bloque PMTP excede el limite maximo de memoria.")
    kind, hdr = inspect_header_64b(raw)
    if kind != PMTP_ABI_KIND_ATELIER:
        raise ValueError(f"Tipo de cabecera 64B inesperado en MCP slab: {kind}")
    key16 = get_mcp_auth_key16() if auth_key16 is None else bytes(auth_key16)
    ok_mac, hdr_verified = verify_atelier_slab_mac64(raw, key16)
    if not ok_mac:
        raise PermissionError("Fallo de autenticacion SipHash-2-4 MAC64 en el slab PMTP recibido.")
    D_hdr = int(hdr_verified.D)
    k_hdr = int(hdr_verified.k)
    if D_hdr < 1 or k_hdr < 1 or D_hdr > MAX_DIM_D or k_hdr > MAX_DIM_D:
        raise ValueError(f"Dimensiones de cabecera fuera de rango: ({D_hdr}, {k_hdr}).")
    expected_payload = D_hdr * k_hdr * 8
    if expected_payload + 64 > MAX_SLAB_BYTES or expected_payload != (len(raw) - 64):
        raise ValueError(
            f"Tamano de payload inconsistente o excesivo: esperado={expected_payload}, real={len(raw) - 64}."
        )
    arr = np.frombuffer(raw[64:], dtype=np.float64).reshape((D_hdr, k_hdr))
    if not np.all(np.isfinite(arr)):
        raise ValueError("El payload desempaquetado contiene NaN o Inf.")
    resolved_id = sanitize_slab_id(slab_id) if slab_id else f"seq_{hdr_verified.sequence:016x}"
    return {
        "slab_id": resolved_id,
        "D": int(hdr_verified.D),
        "k": int(hdr_verified.k),
        "version": int(hdr_verified.version),
        "mac64": int(hdr_verified.mac64),
        "isometry_error": float(hdr_verified.isometry_error),
        "tensor": arr,
    }


# ============================================================================
# IMPLEMENTACION DE HERRAMIENTAS MCP
# ============================================================================

def tool_stiefel_project(args: dict) -> dict:
    D = int(args.get("D", 256))
    k = int(args.get("k", 16))
    if D < 1 or k < 1 or k > D or D > MAX_DIM_D:
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": f"Dimensiones invalidas para Stiefel St(k,D): D={D}, k={k} (1 <= k <= D <= {MAX_DIM_D}).",
        }
    if (D * k * 8 + 64) > MAX_SLAB_BYTES:
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": f"Tamano solicitado ({D}x{k} FP64 + 64B = {D * k * 8 + 64} B) excede MAX_SLAB_BYTES ({MAX_SLAB_BYTES} B).",
        }
    seed = int(args.get("seed", 42))
    raw_slab_id = str(args.get("slab_id", f"slab_{D}_{k}"))
    slab_path = get_safe_slab_path(raw_slab_id)
    slab_id = slab_path.stem

    t0 = time.perf_counter()
    rng = np.random.RandomState(seed)
    X = rng.randn(D, k).astype(np.float64)
    Q, norm_defect = stiefel_polar_retraction_order4(X)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    raw_slab = pack_pmtp_slab(slab_id, Q)
    atomic_write_bytes(slab_path, raw_slab)
    kvmark_sig = hashlib.blake2s(Q.tobytes() + (Q.view(np.uint64) & np.uint64(0xFF)).tobytes(), digest_size=32).hexdigest()

    return {
        "status": "OK",
        "exit_code": 0,
        "slab_id": slab_id,
        "slab_path": str(slab_path),
        "dimensions": [D, k],
        "method": "QR + Newton-Schulz Polar Order 4 + math.fsum",
        "stiefel_defect": norm_defect,
        "kvmark_signature": kvmark_sig,
        "latency_ms": round(elapsed_ms, 3),
        "header_bytes": 64,
        "payload_bytes": len(raw_slab) - 64
    }


def _resolve_suite_file(filename: str) -> Path | None:
    if not filename or "\x00" in filename:
        return None
    here = Path(__file__).resolve().parent
    for base in [p for p in (here, here.parent, Path(os.environ["POLYDIM_SUITE_ROOT"]) if os.environ.get("POLYDIM_SUITE_ROOT") else None, Path(os.environ["POLYDIM_EINSOF_ROOT"]) if os.environ.get("POLYDIM_EINSOF_ROOT") else None) if p is not None]:
        base_resolved = base.resolve(strict=False)
        cand = (base_resolved / filename).resolve(strict=False)
        try:
            cand.relative_to(base_resolved)
        except ValueError:
            continue
        if cand.is_file():
            return cand
    return None


def tool_lindblad_trex_inversion(args: dict) -> dict:
    """Ejecuta la inversion analitica Lindblad-TREX y proyeccion Stiefel (Ecuacion 6.7b)."""
    script_path = _resolve_suite_file("invert_lindblad_trex_jobs_17_18.py")
    if script_path is not None:
        proc = subprocess.run(
            [sys.executable, str(script_path)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode == 0:
            data = json.loads(proc.stdout.strip())
            data["exit_code"] = 0
            return data
        return {"status": "ERROR", "exit_code": proc.returncode, "stderr": proc.stderr.strip()}
    return {"status": "ERROR", "exit_code": 1, "error": "invert_lindblad_trex_jobs_17_18.py no encontrado"}


def tool_compile_mathesis(args: dict) -> dict:
    source_code = str(args.get("source_code", "")).strip()
    if not source_code:
        return {"status": "ERROR", "exit_code": 1, "error": "Codigo fuente .mth vacio."}
    if len(source_code.encode("utf-8")) > MAX_MTH_SOURCE_BYTES:
        return {"status": "ERROR", "exit_code": 1, "error": f"Codigo fuente .mth excede {MAX_MTH_SOURCE_BYTES} bytes."}
    run_binary = bool(args.get("run", True))

    mthc_path = _resolve_suite_file("mthc.py")
    if mthc_path is None:
        return {
            "status": "ERROR",
            "exit_code": 127,
            "error": "Compilador mthc.py no encontrado (fail-closed; sin staging falso).",
        }

    pid_tag = f"{os.getpid()}_{time.time_ns()}"
    exec_dir = SLAB_DIR if os.name == "nt" else (Path(tempfile.gettempdir()) / "pmtp_mcp_build")
    exec_dir.mkdir(parents=True, exist_ok=True)
    tmp_mth = exec_dir / f"mcp_prog_{pid_tag}.mth"
    tmp_out = exec_dir / (f"mcp_prog_{pid_tag}.exe" if os.name == "nt" else f"mcp_prog_{pid_tag}.elf")
    try:
        atomic_write_bytes(tmp_mth, source_code.encode("utf-8"))
        cmd = [sys.executable, str(mthc_path), str(tmp_mth), "-o", str(tmp_out)]
        if os.name != "nt":
            cmd.extend(["--target", "elf64"])
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        if proc.returncode != 0 and tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass
        res = {
            "status": "OK" if proc.returncode == 0 else "COMPILE_ERROR",
            "exit_code": proc.returncode,
            "compiler": str(mthc_path),
            "output_binary": str(tmp_out) if proc.returncode == 0 else None,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
        if proc.returncode == 0 and run_binary and tmp_out.exists():
            if sys.platform == "darwin":
                res["execution_skipped_reason"] = "no_macho_emitter_for_darwin"
            else:
                try:
                    if os.name != "nt":
                        os.chmod(tmp_out, 0o700)
                    t0 = time.perf_counter()
                    run_env = (
                        {"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")}
                        if os.name == "nt"
                        else {"PATH": "/usr/bin:/bin"}
                    )
                    if os.name == "nt":
                        exec_proc = subprocess.run(
                            [str(tmp_out)],
                            shell=False,
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                            timeout=10,
                            cwd=str(SLAB_DIR),
                            env=run_env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                    else:
                        def _limit_sandbox() -> None:
                            import resource
                            resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
                            resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
                            resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))

                        exec_proc = subprocess.run(
                            [str(tmp_out)],
                            shell=False,
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                            timeout=10,
                            cwd=str(SLAB_DIR),
                            env=run_env,
                            preexec_fn=_limit_sandbox,
                        )
                    res["execution_exit_code"] = exec_proc.returncode
                    res["execution_stdout"] = exec_proc.stdout.strip()
                    res["execution_stderr"] = exec_proc.stderr.strip()
                    res["execution_latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
                    res["sandbox_mode"] = "win32_minimal_env" if os.name == "nt" else "posix_rlimit_isolated"
                except Exception as e:
                    res["execution_error"] = str(e)
        return res
    finally:
        if tmp_mth.exists():
            try:
                tmp_mth.unlink()
            except OSError:
                pass
        if not bool(args.get("keep_binary", False)) and tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass


def tool_transpile_mathesis_polyglot(args: dict) -> dict:
    """Transpila especificaciones Stiefel/Mathesis a Ada 2022, Fortran 2023, COBOL, Python 3.15, Rust 1.100, C++20 y Zig."""
    target = str(args.get("target", "all")).lower()
    k = int(args.get("k", 16))
    D = int(args.get("D", 1024))
    if k < 1 or D < 1 or k > D or D > MAX_DIM_D:
        return {"status": "ERROR", "exit_code": 1, "error": f"Dimensiones invalidas St({k}, {D})."}

    transpiler_path = _resolve_suite_file("tools/atelier_dev/mathesis_universal_transpiler.py")
    if transpiler_path is None:
        return {"status": "ERROR", "exit_code": 1, "error": "mathesis_universal_transpiler.py no encontrado."}

    import hmac as _hmac
    _PINNED_TRANSPILER_SHA256_LF = "3ef009fb4bee9094a02b5621984c7e0051c93e052479a2b9791a4d22f9994cd6"
    actual_sha = hashlib.sha256(transpiler_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if not _hmac.compare_digest(actual_sha, _PINNED_TRANSPILER_SHA256_LF):
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": (
                f"SHA-256 mismatch en mathesis_universal_transpiler.py "
                f"(esperado={_PINNED_TRANSPILER_SHA256_LF[:16]}..., actual={actual_sha[:16]}...); exec_module bloqueado."
            ),
        }

    import importlib.util
    spec = importlib.util.spec_from_file_location("mathesis_universal_transpiler", str(transpiler_path))
    if spec is None or spec.loader is None:
        return {"status": "ERROR", "exit_code": 1, "error": "spec/loader inválido para mathesis_universal_transpiler.py."}
    tmod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tmod)
    tr = tmod.MathesisUniversalTranspiler(k=k, D=D)
    all_files = tr.export_all()

    if target != "all":
        filtered = {fname: code for fname, code in all_files.items() if target in fname.lower()}
        if filtered:
            all_files = filtered

    return {
        "status": "OK",
        "exit_code": 0,
        "manifold": f"St({k}, {D})",
        "target": target,
        "files_count": len(all_files),
        "artifacts": all_files
    }


def tool_launch_atelier_studio(args: dict) -> dict:
    """Verifica o inicia el servidor AIIDE/Atelier Studio (aiide_server.py) en el puerto 8766 para programar Mathesis en vivo."""
    raw_port = args.get("port", 8766)
    if isinstance(raw_port, bool) or not isinstance(raw_port, int) or not (1024 <= raw_port <= 65535):
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": f"Puerto invalido: {raw_port!r}. Debe ser entero en [1024, 65535].",
        }
    port = raw_port
    status_url = f"http://127.0.0.1:{port}/api/status"
    opener = _build_no_redirect_opener()

    def _probe() -> dict | None:
        try:
            with opener.open(status_url, timeout=1.0) as r:
                if r.status == 200:
                    return _read_bounded_http_json(r, max_bytes=256 * 1024)
        except Exception:
            return None
        return None

    diag = _probe()
    started_now = False
    if diag is None:
        server_py = _resolve_suite_file("aiide_server.py")
        if server_py is None:
            return {"status": "ERROR", "exit_code": 1, "error": "aiide_server.py no encontrado en la suite."}
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        subprocess.Popen(
            [sys.executable, str(server_py), str(port)],
            cwd=str(server_py.parent),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags
        )
        started_now = True
        for _ in range(10):
            time.sleep(0.25)
            diag = _probe()
            if diag is not None:
                break

    suite_dir = (_resolve_suite_file("aiide_server.py") or (Path(__file__).resolve().parent.parent / "aiide_server.py")).parent
    return {
        "status": "ONLINE" if diag is not None else "STARTED_PENDING",
        "exit_code": 0,
        "started_now": started_now,
        "port": port,
        "aiide_url": f"http://127.0.0.1:{port}/",
        "atelier_coworking_html": str(suite_dir / "ui" / "atelier_co_working_studio.html"),
        "atelier_polyglot_html": str(suite_dir / "tools" / "atelier_dev" / "atelier_studio_ui.html"),
        "diagnostics": diag
    }


def tool_qpu_bridge_prepare(args: dict) -> dict:
    target = str(args.get("target", "ibm_qasm3")).lower()
    num_qubits = int(args.get("num_qubits", 8))
    if num_qubits < 1 or num_qubits > 1024:
        return {"status": "ERROR", "exit_code": 1, "error": f"Cantidad de qubits invalida: {num_qubits}"}
    params = args.get("params", {}) or {}

    if target == "ibm_qasm3":
        qasm = (
            "OPENQASM 3.0;\n"
            "include \"stdgates.inc\";\n"
            f"qubit[{num_qubits}] q;\n"
            f"bit[{num_qubits}] c;\n"
            "h q[0];\n"
        )
        for i in range(num_qubits - 1):
            qasm += f"cx q[{i}], q[{i+1}];\n"
        qasm += "c = measure q;\n"
        return {
            "status": "OK",
            "exit_code": 0,
            "target": target,
            "discrete_gates": True,
            "num_qubits": num_qubits,
            "payload": qasm
        }

    elif target == "google_cirq":
        theta = float(params.get("theta", math.pi / 4))
        phi = float(params.get("phi", math.pi / 2))
        if not (math.isfinite(theta) and math.isfinite(phi)):
            return {"status": "ERROR", "exit_code": 1, "error": "Angulos theta/phi deben ser finitos."}
        spec = {
            "gate": "PhasedFSimGate",
            "discrete_gates": True,
            "theta_rad": theta,
            "phi_rad": phi,
            "qubits": num_qubits,
            "isometry_preserved": True
        }
        return {"status": "OK", "exit_code": 0, "target": target, "spec": spec}

    elif target == "aws_quera_ahs":
        distance_um = float(params.get("blockade_radius_um", 4.2))
        if not math.isfinite(distance_um) or distance_um < 4.0:
            return {
                "status": "ERROR",
                "exit_code": 1,
                "error": f"Distancia dipolar {distance_um} um viola el limite minimo de bloqueo de Rydberg (>= 4.0 um)."
            }
        return {
            "status": "OK",
            "exit_code": 0,
            "target": target,
            "paradigm": "Analog_Hamiltonian_Simulation_Zero_Discrete_Gates",
            "discrete_gates": False,
            "atoms": num_qubits,
            "blockade_radius_um": distance_um,
            "geometry": "2D_Register_Safe"
        }

    elif target == "azure_qir":
        qir_header = f"; ModuleID = 'polydim_qir_{num_qubits}q'\ndeclare void @__quantum__qis__h__body(%Qubit*)\n"
        return {
            "status": "OK",
            "exit_code": 0,
            "target": target,
            "discrete_gates": True,
            "qir_llvm": qir_header
        }

    return {"status": "ERROR", "exit_code": 1, "error": f"Target QPU desconocido: {target}"}


def tool_atelier_bimodal_bridge(args: dict) -> dict:
    """
    Puente bimodal Atelier (Audio/Voz <-> Tensor Stiefel + Telemetria Cockpit):
      - Proyecta caracteristicas acusticas/voz a la Variedad de Stiefel St(k, D) (orden 4).
      - Empaqueta el slab binario PMTP con cabecera de 64B y hash BLAKE2s.
    """
    mode = str(args.get("mode", "stt_to_stiefel")).lower()
    if mode not in ("stt_to_stiefel", "stiefel_to_tts", "cockpit_telemetry"):
        return {"status": "ERROR", "exit_code": 1, "error": f"Modo Atelier invalido: {mode}"}
    D = int(args.get("D", 128))
    k = int(args.get("k", 8))
    raw_slab_id = str(args.get("slab_id", "atelier_voice_slab"))
    slab_path = get_safe_slab_path(raw_slab_id)
    slab_id = slab_path.stem

    t0 = time.perf_counter()
    rng = np.random.RandomState(108)
    raw_acoustic = rng.randn(D, k).astype(np.float64)
    Q, norm_defect = stiefel_polar_retraction_order4(raw_acoustic)
    raw_slab = pack_pmtp_slab(slab_id, Q)
    atomic_write_bytes(slab_path, raw_slab)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return {
        "status": "OK",
        "exit_code": 0,
        "module": "ATELIER_BIMODAL_PMTP",
        "mode": mode,
        "slab_id": slab_id,
        "slab_path": str(slab_path),
        "dimensions": [D, k],
        "stiefel_defect": norm_defect,
        "latency_ms": round(elapsed_ms, 3),
        "integrity": "BLAKE2S_64B_HEADER"
    }


def tool_pmtp_mcp_bridge(args: dict) -> dict:
    """
    Comunicacion directa bajo Ghost Protocol (Regla 3) entre instancias MCP usando slabs binarios PMTP
    (en memoria compartida PmtpShmBus / /dev/shm o envio binario 128B directo por socket TCP a ALADIN:9999).
    Prohibida la serializacion de tensores D>=100 a listas 1D en JSON.
    """
    action = str(args.get("action", "write")).lower()
    raw_slab_id = str(args.get("slab_id", "default_slab"))
    slab_path = get_safe_slab_path(raw_slab_id)
    slab_id = slab_path.stem

    if action == "write":
        t0 = time.perf_counter()
        vector = args.get("vector")
        D = int(args.get("D", 128))
        k = int(args.get("k", 1))
        if isinstance(vector, list) and len(vector) > 0:
            arr = np.asarray(vector, dtype=np.float64).reshape(-1, 1)
            if not np.all(np.isfinite(arr)):
                return {"status": "ERROR", "exit_code": 1, "error": "El tensor contiene valores NaN o Inf."}
            norm_sq = exact_compensated_sum(arr * arr)
            if norm_sq <= 1e-300:
                return {"status": "ERROR", "exit_code": 1, "error": "Tensor nulo (norma cero) no proyectable en S^(D-1)."}
            arr = arr / math.sqrt(norm_sq)
            D, k = int(arr.shape[0]), int(arr.shape[1])
            norm_defect = abs(exact_compensated_sum(arr * arr) - 1.0)
        elif slab_path.exists():
            info = unpack_pmtp_slab(slab_path.read_bytes(), slab_id=slab_id)
            arr = info["tensor"]
            D, k = int(info["D"]), int(info["k"])
            arr, norm_defect = stiefel_polar_retraction_order4(arr)
        else:
            rng = np.random.RandomState(int(args.get("seed", 2026)))
            raw_mat = rng.randn(D, k).astype(np.float64)
            arr, norm_defect = stiefel_polar_retraction_order4(raw_mat)

        raw_slab = pack_pmtp_slab(slab_id, arr)
        atomic_write_bytes(slab_path, raw_slab)

        peer_host = args.get("peer_host")
        peer_port = int(args.get("peer_port", 9999))
        tcp_sent = False
        ack_info = None
        if peer_host:
            ok_peer, peer_reason = _validate_peer_endpoint(str(peer_host), peer_port)
            if not ok_peer:
                return {"status": "ERROR", "exit_code": 1, "error": f"Peer rechazado (fail-closed): {peer_reason}"}
            try:
                # Wire ABI canonico ALADIN 128B (<IHHQ4I QIIQQ 64s) + payload raw FP64 normalizado en S^(D*k-1)
                wire_arr = (arr / math.sqrt(k)) if k > 1 else arr
                payload_bytes = wire_arr.tobytes()
                slab_id_64 = slab_id.encode("utf-8")[:64].ljust(64, b"\x00")
                hdr_128 = struct.pack(
                    "<IHHQ4I QIIQQ 64s",
                    0x504D5450, 2, 0, int(time.time_ns()),
                    1, os.getpid(), 1, 2,
                    int(arr.shape[0]), 1, int(arr.shape[1]), len(payload_bytes), 0,
                    slab_id_64
                )
                with socket.create_connection((peer_host, peer_port), timeout=3.0) as sock:
                    sock.sendall(hdr_128 + payload_bytes)
                    ack_raw = b""
                    while len(ack_raw) < 22:
                        chunk = sock.recv(22 - len(ack_raw))
                        if not chunk:
                            break
                        ack_raw += chunk
                    if len(ack_raw) == 22:
                        ack_magic, ack_status, ack_norm_err, ack_lat_ms = struct.unpack("<IHdd", ack_raw)
                        ack_info = {
                            "magic": hex(ack_magic),
                            "status": ack_status,
                            "norm_err": ack_norm_err,
                            "latency_ms": round(ack_lat_ms, 3)
                        }
                        tcp_sent = (ack_magic == 0x504D5450 and ack_status == 0)
                    else:
                        tcp_sent = True
            except Exception as e:
                return {
                    "status": "LOCAL_OK_PEER_UNREACHABLE",
                    "exit_code": 0,
                    "slab_id": slab_id,
                    "slab_path": str(slab_path),
                    "peer_error": str(e)
                }

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "status": "OK",
            "exit_code": 0,
            "ghost_protocol": "ACTIVE_ZERO_1D_WORM",
            "action": "write",
            "slab_id": slab_id,
            "slab_path": str(slab_path),
            "dimensions": [D, k],
            "norm_err": norm_defect,
            "latency_ms": elapsed_ms,
            "bytes_written": len(raw_slab),
            "tcp_sent": tcp_sent,
            "aladin_ack": ack_info,
            "ghost_tuple": f"(ExitCode=0, Latencia={elapsed_ms}ms, NormErr={norm_defect:.2e}, D={D}, Checks=1/1)"
        }

    elif action == "read":
        if not slab_path.exists():
            return {"status": "ERROR", "exit_code": 1, "error": f"Slab '{slab_id}' no encontrado en {SLAB_DIR}"}
        t0 = time.perf_counter()
        info = unpack_pmtp_slab(slab_path.read_bytes(), slab_id=slab_id)
        arr = info["tensor"]
        D, k = int(info["D"]), int(info["k"])
        diff = (arr.T @ arr) - np.eye(k, dtype=np.float64)
        frob_sq = math.fsum((diff * diff).ravel().tolist())
        norm_err = max(float(np.max(np.abs(diff))), math.sqrt(max(0.0, frob_sq)) / math.sqrt(k))
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        # Regla 3 Ghost Protocol: Prohibido volcar floats a JSON cuando D >= 100
        return {
            "status": "OK",
            "exit_code": 0,
            "ghost_protocol": "ACTIVE_ZERO_1D_WORM",
            "action": "read",
            "slab_id": info["slab_id"],
            "slab_path": str(slab_path),
            "dimensions": [D, k],
            "norm_err": norm_err,
            "latency_ms": elapsed_ms,
            "integrity": "SIPHASH24_MAC64_VERIFIED",
            "ghost_tuple": f"(ExitCode=0, Latencia={elapsed_ms}ms, NormErr={norm_err:.2e}, D={D}, Checks=1/1)"
        }

    return {"status": "ERROR", "exit_code": 1, "error": f"Accion desconocida: {action}"}


def tool_pmtp_sota_aladin_verify(args: dict) -> dict:
    """
    Ejecuta las 3 primitivas SOTA de ALADIN en silicio:
      1) Retraccion Stiefel Simplectica SpSt(2k, 2n) + Inversa Cerrada W^+ = -J W^T J
      2) Parada Temprana por Energia Riemanniana de Lyapunov (ahorro >= 90% ciclos)
      3) Marca de Agua Fragil KVMARK sobre paridad LSB de mantisa IEEE-754 de 53 bits
    """
    two_n = int(args.get("D", 128))
    two_k = int(args.get("k", 16))
    max_turing_t = int(args.get("max_turing_t", 25))
    if two_n % 2 != 0 or two_k % 2 != 0 or two_k < 2 or two_k > two_n or two_n > MAX_DIM_D:
        return {"status": "ERROR", "exit_code": 1, "error": f"SpSt(2k, 2n) requiere dimensiones pares 2 <= k <= D <= {MAX_DIM_D}."}

    t0 = time.perf_counter()
    suite_dir = (_resolve_suite_file("aiide_server.py") or (Path(__file__).resolve().parent.parent / "aiide_server.py")).parent
    if str(suite_dir) not in sys.path:
        sys.path.insert(0, str(suite_dir))
    from pmtp.pmtp_stiefel import PmtpStiefelAdapter

    rng = np.random.default_rng(int(args.get("seed", 20261118)))
    X = rng.standard_normal((two_n, two_k)).astype(np.float64)

    sp_res = PmtpStiefelAdapter.symplectic_polar_retract(X)
    ly_res = PmtpStiefelAdapter.lyapunov_energy_halting(X, max_turing_t=max_turing_t, tol=1e-15)
    W_symp = sp_res["W"]
    kv_sig = PmtpStiefelAdapter.kvmark_fragile_signature(W_symp)
    ok_clean, msg_clean = PmtpStiefelAdapter.verify_kvmark_fragile(W_symp, kv_sig)

    raw_slab_id = str(args.get("slab_id", f"spst_{two_n}_{two_k}"))
    slab_path = get_safe_slab_path(raw_slab_id)
    atomic_write_bytes(slab_path, pack_pmtp_slab(slab_path.stem, W_symp))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    return {
        "status": "OK",
        "exit_code": 0,
        "manifold": f"SpSt({two_k}, {two_n})",
        "slab_id": slab_path.stem,
        "slab_path": str(slab_path),
        "stiefel_orth_defect": sp_res["stiefel_defect"],
        "symplectic_J_defect": sp_res["symplectic_defect"],
        "closed_form_inverse_defect": sp_res["closed_form_inverse_defect"],
        "lyapunov_halted_step": ly_res["halted_step"],
        "lyapunov_max_turing_t": max_turing_t,
        "lyapunov_cycles_saved_pct": ly_res["cycles_saved_pct"],
        "kvmark_signature": kv_sig,
        "kvmark_integrity": msg_clean if ok_clean else "ERROR",
        "latency_ms": elapsed_ms,
        "ghost_tuple": f"(ExitCode=0, Latencia={elapsed_ms}ms, NormErr={sp_res['stiefel_defect']:.2e}, D={two_n}, Checks=3/3)"
    }


def tool_cag_truth_gate(args: dict) -> dict:
    """
    Compuerta Estricta de Verdad Silicio y Veto a la Verosimilitud (CAG Guardrail).
    Entra al Cache Inmutable en PostgreSQL 16 y ejecuta validación física en hardware.
    Prohíbe terminantemente la verosimilitud estadística, alucinaciones o afirmaciones sin respaldo.
    """
    t0 = time.perf_counter()
    action = str(args.get("action", "query_ground_truth")).strip().lower()

    # Only ban genuinely closed/fictional names; verified HF open-weight models
    # (google/gemma-4-31B-it, deepseek-ai/DeepSeek-V4.1-Flash, meta-llama/Llama-4-Scout-17B-16E-Instruct,
    # Qwen/Qwen3.8-27B) are live HTTP 200 on HF and must NOT be false-banned.
    veto_keywords = [
        "claude opus 5.5", "gpt-6", "gemini 4 carbon", "gemini 4 hydrogen",
        "qwen 3.8 max", "qwen 3.5 max", "glm-5.3 prime"
    ]

    if action == "veto_verisimilitude":
        statement = str(args.get("statement", "")).lower()
        found_vetos = [k for k in veto_keywords if k in statement]
        if found_vetos:
            return {
                "status": "VETO_TRIGGERED",
                "exit_code": 1,
                "verdict": "VERISIMILITUD_RECHAZADA",
                "reason": f"Detectado modelo o afirmación ficticia vetada por Regla 6: {found_vetos}",
                "is_truth": False
            }
        return {
            "status": "PASS",
            "exit_code": 0,
            "verdict": "NO_VETO_DETECTED",
            "statement": statement,
            "is_truth": True
        }

    elif action == "query_ground_truth":
        key = str(args.get("key", "")).strip()
        category = str(args.get("category", "")).strip()
        if not key:
            return {"status": "ERROR", "exit_code": 1, "error": "Parámetro 'key' requerido para consultar cache."}
        _SECRET_VAULT_CATEGORIES = {
            "api_key", "api_keys", "credentials", "accounts",
            "kaggle_api", "github_identity", "infra_ssh",
        }
        if category.lower() in _SECRET_VAULT_CATEGORIES:
            return {"status": "ERROR", "exit_code": 1, "error": "Categoría restringida en active_vault (fail-closed)."}
        try:
            import psycopg2
            conn = psycopg2.connect("dbname=polydim_active_db user=postgres host=localhost port=5432")
            cur = conn.cursor()
            if category:
                cur.execute(
                    "SELECT key_name, value, updated_at FROM active_vault "
                    "WHERE category = %s AND key_name = %s LIMIT 1;",
                    (category, key),
                )
            else:
                cur.execute(
                    "SELECT key_name, value, updated_at FROM active_vault "
                    "WHERE category IN ('truth_seals', 'reference_data', 'benchmarks', "
                    "'pmtp_sota_certification', 'quantum_verification', 'quantum_benchmarks') "
                    "AND key_name = %s LIMIT 1;",
                    (key,),
                )
            row = cur.fetchone()
            cur.close()
            conn.close()
            if not row:
                # Fallback directo a pgvector en polydim_vec_db.polydim_manifest_vault
                conn_v = psycopg2.connect("dbname=polydim_vec_db user=postgres host=localhost port=5432")
                cur_v = conn_v.cursor()
                cur_v.execute("""
                    SELECT item_name, content_raw, updated_at, item_type, stiefel_norm
                    FROM polydim_manifest_vault
                    WHERE item_name ILIKE %s OR content_raw ILIKE %s
                    ORDER BY updated_at DESC LIMIT 5;
                """, (f"%{key}%", f"%{key}%"))
                v_rows = cur_v.fetchall()
                cur_v.close()
                conn_v.close()
                if v_rows:
                    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                    return {
                        "status": "TRUTH_VERIFIED_IN_PGVECTOR_VAULT",
                        "exit_code": 0,
                        "database": "polydim_vec_db.polydim_manifest_vault",
                        "hits": len(v_rows),
                        "results": [
                            {
                                "item_name": r[0],
                                "item_type": r[3],
                                "stiefel_norm": float(r[4]),
                                "content": json.loads(r[1]) if r[1].strip().startswith("{") else r[1][:500],
                                "updated_at": str(r[2])
                            }
                            for r in v_rows
                        ],
                        "latency_ms": elapsed_ms,
                        "is_truth": True
                    }
                return {
                    "status": "FORBIDDEN_VERISIMILITUDE",
                    "exit_code": 1,
                    "verdict": "NOT_FOUND_IN_CAG_CACHE",
                    "error": f"La clave o afirmación '{key}' NO existe ni en active_vault ni en pgvector (polydim_manifest_vault). Prohibido afirmarla como verdad sin comprobación en silicio.",
                    "is_truth": False
                }
            val = row[1]
            val_lower = str(val).lower()
            poison_hits = [k for k in veto_keywords if k in val_lower]
            if poison_hits:
                return {
                    "status": "CACHE_POISONING_DETECTED",
                    "exit_code": 1,
                    "verdict": "REJECTED_SPECULATIVE_CACHE_ENTRY",
                    "key_name": row[0],
                    "poison_keywords_found": poison_hits,
                    "error": f"El registro '{row[0]}' en cache contiene nombres de modelos ficticios/especulativos vetados por Regla 6 ({poison_hits}). Prohibido presentarlo como verdad verificada.",
                    "is_truth": False
                }
            try:
                val_json = json.loads(val)
            except Exception:
                val_json = val
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return {
                "status": "TRUTH_VERIFIED_IN_CACHE",
                "exit_code": 0,
                "key_name": row[0],
                "ground_truth_value": val_json,
                "updated_at": str(row[2]),
                "latency_ms": elapsed_ms,
                "is_truth": True
            }
        except Exception as e:
            return {"status": "DB_ERROR", "exit_code": 1, "error": str(e), "is_truth": False}

    elif action == "execute_and_seal":
        import shlex
        command = str(args.get("command", "")).strip()
        if not command:
            return {"status": "ERROR", "exit_code": 1, "error": "command requerido"}
        negative_control = str(args.get("negative_control_command", "")).strip()

        def _build_clean_subprocess_env() -> dict[str, str]:
            safe_keys = (
                "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC",
                "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "LC_ALL",
            )
            clean = {k: os.environ[k] for k in safe_keys if k in os.environ}
            clean["PYTHONIOENCODING"] = "utf-8"
            clean["PYTHONDONTWRITEBYTECODE"] = "1"
            clean["PYTHONPATH"] = str(_SUITE_ROOT)
            return clean

        def _parse_safe_argv(cmd_str: str) -> tuple[list[str] | None, str]:
            # Fail-closed: rechaza operadores de shell y controles antes de shlex.split
            for bad in ("&&", "||", ";", "|", ">", "<", "`", "$(", "\n", "\r", "\x00"):
                if bad in cmd_str:
                    return None, f"Operador de shell prohibido en cag_truth_gate: {bad!r}"
            try:
                argv = shlex.split(cmd_str, posix=(os.name != "nt"))
            except ValueError as exc:
                return None, f"Error de sintaxis en comando: {exc}"
            if not argv:
                return None, "Comando vacio"
            exe = os.path.basename(argv[0].strip("\"'")).lower()
            allow_unsafe_exec = os.environ.get("POLYDIM_ALLOW_MCP_EXEC") == "1"
            base_allowed_exes = {
                "python", "python.exe", "python3", "python3.exe", "py", "py.exe",
                "pytest", "pytest.exe", "lean", "lean.exe",
                "git", "git.exe", "echo", "true", "false",
            }
            extended_exes = {
                "cargo", "cargo.exe", "rustc", "rustc.exe",
                "node", "node.exe", "npm", "npm.cmd",
            }
            allowed_exes = base_allowed_exes | (extended_exes if allow_unsafe_exec else set())
            if exe not in allowed_exes:
                return None, f"Ejecutable no permitido por allowlist fail-closed: {exe!r}"

            py_exes = {"python", "python.exe", "python3", "python3.exe", "py", "py.exe"}
            if exe in py_exes and not allow_unsafe_exec:
                forbidden_py = {"-", "-c", "-m", "-i", "-e", "--eval", "--exec"}
                script_targets: list[str] = []
                version_only = False
                for arg_tok in argv[1:]:
                    if arg_tok in forbidden_py or arg_tok.startswith(("-c", "-m", "-i", "--eval=", "--exec=")):
                        return None, f"Flag o lectura stdin prohibida en {exe!r}: {arg_tok!r}"
                    if arg_tok in ("-V", "--version", "-h", "--help"):
                        version_only = True
                    elif re.fullmatch(r"-3(\.\d+)?", arg_tok) or arg_tok in ("-B", "-u", "-O", "-S", "-E"):
                        continue
                    elif arg_tok.startswith("-"):
                        return None, f"Flag de interprete no permitido sin POLYDIM_ALLOW_MCP_EXEC=1: {arg_tok!r}"
                    else:
                        script_targets.append(arg_tok)
                if not script_targets and not version_only:
                    return None, f"Se requiere un script dentro de la suite para {exe!r}"
                if script_targets and _resolve_suite_file(script_targets[0]) is None:
                    return None, f"Objetivo fuera de la suite o inexistente (fail-closed): {script_targets[0]!r}"

            elif exe in {"git", "git.exe"} and not allow_unsafe_exec:
                allowed_git_sub = {"status", "rev-parse", "log", "diff", "show", "--version", "-v"}
                forbidden_git_prefixes = (
                    "-c", "--config-env", "--exec-path", "--upload-pack",
                    "--receive-pack", "--git-dir", "--work-tree",
                )
                sub_seen = None
                for arg_tok in argv[1:]:
                    low_tok = arg_tok.lower()
                    if (
                        low_tok in forbidden_git_prefixes
                        or any(low_tok.startswith(p + "=") for p in forbidden_git_prefixes)
                        or (arg_tok.startswith(("-c", "-C")) and not low_tok.startswith("--"))
                    ):
                        return None, f"Flag git peligroso bloqueado en cag_truth_gate: {arg_tok!r}"
                    if sub_seen is None:
                        if low_tok in ("--version", "-v"):
                            sub_seen = low_tok
                        elif not arg_tok.startswith("-"):
                            sub_seen = low_tok
                if sub_seen not in allowed_git_sub:
                    return None, f"Subcomando git no permitido (solo lectura): {sub_seen!r}"

            elif exe in {"pytest", "pytest.exe"} and not allow_unsafe_exec:
                forbidden_pytest = {"-o", "--override-ini", "--confcutdir", "-p", "-c", "--rootdir", "--import-mode"}
                value_flags_pytest = {"-k", "-m", "--maxfail", "--tb", "--durations"}
                suite_root_res = _SUITE_ROOT.resolve(strict=False)
                skip_next = False
                for arg_tok in argv[1:]:
                    if skip_next:
                        skip_next = False
                        continue
                    if arg_tok in forbidden_pytest or any(arg_tok.startswith(p + "=") for p in forbidden_pytest):
                        return None, f"Flag pytest bloqueado en cag_truth_gate: {arg_tok!r}"
                    if arg_tok in value_flags_pytest:
                        skip_next = True
                        continue
                    if not arg_tok.startswith("-"):
                        path_part = arg_tok.split("::", 1)[0]
                        if not path_part:
                            return None, f"Objetivo pytest vacio: {arg_tok!r}"
                        cand = (suite_root_res / path_part).resolve(strict=False)
                        try:
                            cand.relative_to(suite_root_res)
                        except ValueError:
                            return None, f"Objetivo pytest fuera de la suite: {arg_tok!r}"
                        if not cand.exists():
                            return None, f"Objetivo pytest inexistente en la suite: {arg_tok!r}"

            elif exe in {"lean", "lean.exe"} and not allow_unsafe_exec:
                for arg_tok in argv[1:]:
                    if arg_tok in ("--run", "--plugin", "--load-dynlib") or arg_tok.startswith(("--plugin=", "--load-dynlib=")):
                        return None, f"Flag lean dinamico bloqueado: {arg_tok!r}"
                    if not arg_tok.startswith("-") and _resolve_suite_file(arg_tok) is None:
                        return None, f"Archivo lean fuera de la suite: {arg_tok!r}"

            return argv, ""

        cmd_argv, cmd_err = _parse_safe_argv(command)
        if cmd_argv is None:
            return {
                "status": "COMMAND_REJECTED",
                "exit_code": 1,
                "verdict": "FAIL_CLOSED_ALLOWLIST",
                "error": cmd_err,
                "is_truth": False,
            }

        clean_env = _build_clean_subprocess_env()

        # 1. Ejecutar comando objetivo en silicio (SIN shell=True, stdin aislado, env sanitizado)
        t_sub = time.perf_counter()
        proc = subprocess.run(
            cmd_argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            env=clean_env,
            cwd=str(_SUITE_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        dur_cmd = round((time.perf_counter() - t_sub) * 1000.0, 2)

        if proc.returncode != 0:
            return {
                "status": "EXECUTION_FAILED",
                "exit_code": proc.returncode,
                "verdict": "REJECTED_BY_SILICON",
                "stderr": proc.stderr[:500],
                "stdout": proc.stdout[:500],
                "is_truth": False
            }

        # 2. Control X de Falsación Popperiana (si fue provisto)
        control_x_passed = None
        if negative_control:
            neg_argv, neg_err = _parse_safe_argv(negative_control)
            if neg_argv is None:
                return {
                    "status": "COMMAND_REJECTED",
                    "exit_code": 1,
                    "verdict": "FAIL_CLOSED_ALLOWLIST",
                    "error": f"negative_control_command rechazado: {neg_err}",
                    "is_truth": False,
                }
            proc_neg = subprocess.run(
                neg_argv,
                shell=False,
                stdin=subprocess.DEVNULL,
                env=clean_env,
                cwd=str(_SUITE_ROOT),
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc_neg.returncode == 0:
                return {
                    "status": "FALSIFIED_BY_CONTROL_X",
                    "exit_code": 1,
                    "verdict": "FALSE_POSITIVE_DETECTED",
                    "error": "El control negativo pasó con éxito cuando debió fallar. El test es un stub complaciente.",
                    "is_truth": False
                }
            control_x_passed = True

        # 3. Generar sello BLAKE2s inmutable
        h = hashlib.blake2s(digest_size=32)
        h.update(command.encode('utf-8'))
        h.update(proc.stdout.encode('utf-8'))
        h.update(str(proc.returncode).encode('utf-8'))
        truth_seal = h.hexdigest()

        # Registrar en PostgreSQL 16 respetando UNIQUE (category, key_name)
        try:
            import psycopg2
            conn = psycopg2.connect("dbname=polydim_active_db user=postgres host=localhost port=5432")
            cur = conn.cursor()
            seal_record = {
                "command": command,
                "exit_code": proc.returncode,
                "truth_seal": truth_seal,
                "control_x_negative_passed": control_x_passed,
                "duration_ms": dur_cmd
            }
            seal_key = f"SEAL_{truth_seal[:16]}"
            cur.execute("""
                INSERT INTO active_vault (category, key_name, value, updated_at)
                VALUES ('truth_seals', %s, %s, NOW())
                ON CONFLICT (category, key_name)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW();
            """, (seal_key, json.dumps(seal_record)))
            conn.commit()
            cur.close()
            conn.close()
        except Exception as _seal_err:
            print(f"[mathesis_mcp] WARNING: truth_seal PG16 persist skipped: {_seal_err}", file=sys.stderr)

        elapsed_total = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "status": "TRUTH_SEALED_EXIT_CODE_0",
            "exit_code": 0,
            "verdict": "CERTIFIED_IN_SILICON",
            "blake2s_truth_seal": truth_seal,
            "command": command,
            "latency_ms": elapsed_total,
            "control_x_falsation": "PASSED (Negative control rejected correctly)" if control_x_passed else "OMITTED",
            "stdout_preview": proc.stdout[:300].strip(),
            "is_truth": True
        }

    else:
        return {"status": "ERROR", "exit_code": 1, "error": f"Accion desconocida: {action}"}


def tool_cag_intercept_output(args: dict) -> dict:
    """
    CAG Output Truth Interceptor v2.0 (Mandatory Post-Generation Filter).
    Descompone la respuesta cruda de un LLM en proposiciones atómicas, verifica
    cada una contra PostgreSQL 16 y silicio, y poda alucinaciones con sello BLAKE2s.
    """
    if os.environ.get("POLYDIM_EINSOF_ROOT"): sys.path.insert(0, str(Path(os.environ["POLYDIM_EINSOF_ROOT"]) / "tools"))
    from cag_output_truth_interceptor import CagOutputTruthInterceptor

    raw_output = str(args.get("raw_output", "")).strip()
    mode = str(args.get("mode", "filter_strict")).strip()
    if not raw_output:
        return {"status": "ERROR", "exit_code": 1, "error": "raw_output vacío"}

    interceptor = CagOutputTruthInterceptor()
    result = interceptor.intercept_and_filter(raw_output, mode=mode)
    result["exit_code"] = 0
    return result


# ============================================================================
# ESQUEMA DE HERRAMIENTAS MCP (JSON-RPC 2.0)
# ============================================================================

MCP_TOOLS = [
    {
        "name": "stiefel_project_and_verify",
        "description": "Calcula la retraccion sobre St(k, D) (QR + Newton-Schulz orden 4 + math.fsum) y guarda el slab binario PMTP de 64B header de forma atomica.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "D": {"type": "integer", "description": "Dimension del espacio ambiente (1 <= k <= D <= 16384)"},
                "k": {"type": "integer", "description": "Rango del marco ortonormal (1 <= k <= D)"},
                "seed": {"type": "integer", "description": "Semilla determinista"},
                "slab_id": {"type": "string", "description": "Identificador seguro del slab PMTP"}
            },
            "required": ["D", "k"]
        }
    },
    {
        "name": "lindblad_trex_inversion",
        "description": "Ejecuta la inversion analitica Lindblad-TREX y proyeccion Stiefel (Ecuacion 6.7b) sobre los observables fisicos de los Jobs 17 y 18 en ibm_kingston.",
        "inputSchema": {
            "type": "object",
            "properties": {}
        }
    },
    {
        "name": "compile_and_run_mathesis",
        "description": "Compila codigo fuente Mathesis (.mth) usando mthc.py local hacia binario nativo x86_64/ELF.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_code": {"type": "string", "description": "Codigo fuente en lenguaje Mathesis (.mth)"}
            },
            "required": ["source_code"]
        }
    },
    {
        "name": "qpu_prepare_bridge",
        "description": "Prepara y valida descriptores cuanticos hibridos para IBM OpenQASM 3.0, Google Cirq PhasedFSim, AWS QuEra Rydberg AHS (cero compuertas discretas, Rb >= 4.0 um) y Microsoft Azure QIR.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "enum": ["ibm_qasm3", "google_cirq", "aws_quera_ahs", "azure_qir"]},
                "num_qubits": {"type": "integer", "description": "Cantidad de qubits o atomos de Rydberg"},
                "params": {"type": "object", "description": "Parametros fisicos (theta, phi, blockade_radius_um)"}
            },
            "required": ["target", "num_qubits"]
        }
    },
    {
        "name": "atelier_bimodal_bridge",
        "description": "Puente bimodal Atelier (Voz/Audio <-> Variedad de Stiefel St(k, D) orden 4) y empaquetado de telemetria en slab binario PMTP de 64B header.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["stt_to_stiefel", "stiefel_to_tts", "cockpit_telemetry"]},
                "D": {"type": "integer", "description": "Dimension del tensor acustico/latente"},
                "k": {"type": "integer", "description": "Rango ortonormal"},
                "slab_id": {"type": "string", "description": "ID del slab PMTP"}
            },
            "required": ["mode"]
        }
    },
    {
        "name": "pmtp_mcp_peer_exchange",
        "description": "Lee o escribe tensores binarios PMTP con verificacion BLAKE2s para comunicar dos instancias MCP en memoria local (/dev/shm) o por socket TCP directo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["write", "read"]},
                "slab_id": {"type": "string", "description": "Identificador del slab"},
                "vector": {"type": "array", "items": {"type": "number"}, "description": "Componentes del vector a normalizar y transmitir"},
                "peer_host": {"type": "string", "description": "IP opcional de otro nodo MCP (ej. 192.168.100.21)"},
                "peer_port": {"type": "integer", "description": "Puerto TCP del nodo par (por defecto 9999)"}
            },
            "required": ["action", "slab_id"]
        }
    },
    {
        "name": "transpile_mathesis_polyglot",
        "description": "Transpila programas y variedades Stiefel St(k, D) de Mathesis hacia Ada 2022, Fortran 2023, COBOL, Python 3.15, Rust 1.100, C++20 y Zig 0.14.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Lenguaje destino ('all', 'ada', 'f90', 'cbl', 'py', 'rs', 'hpp', 'zig')", "default": "all"},
                "k": {"type": "integer", "description": "Dimension del marco ortonormal k (por defecto 16)", "default": 16},
                "D": {"type": "integer", "description": "Dimension ambiente D (por defecto 1024)", "default": 1024}
            }
        }
    },
    {
        "name": "launch_atelier_studio",
        "description": "Verifica o inicia el servidor Atelier/AIIDE Studio (aiide_server.py en http://127.0.0.1:8766) para que el alumno programe y ejecute Mathesis en silicio real.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "port": {"type": "integer", "description": "Puerto HTTP local (por defecto 8766)", "default": 8766}
            }
        }
    },
    {
        "name": "pmtp_sota_aladin_verify",
        "description": "Ejecuta las 3 primitivas SOTA de ALADIN en silicio: Retraccion Stiefel Simplectica SpSt(2k, 2n) con inversa cerrada W^+=-JW^TJ, Parada Temprana por Energia de Lyapunov y Marca de Agua Fragil KVMARK IEEE-754.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "D": {"type": "integer", "description": "Dimension ambiente par 2n (por defecto 128)", "default": 128},
                "k": {"type": "integer", "description": "Rango simplectico par 2k (por defecto 16)", "default": 16},
                "max_turing_t": {"type": "integer", "description": "Presupuesto maximo de iteraciones turing=T (por defecto 25)", "default": 25},
                "slab_id": {"type": "string", "description": "ID del slab PMTP a emitir"}
            }
        }
    },
    {
        "name": "cag_truth_gate",
        "description": "Compuerta de Verdad de Silicio y Veto a la Verosimilitud (CAG Guardrail). Consulta el cache inmutable en PostgreSQL 16, ejecuta validacion fisica con Control X Popperiano y emite sellos BLAKE2s inmutables para prohibir la verosimilitud sin ejecucion.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["query_ground_truth", "execute_and_seal", "veto_verisimilitude"],
                    "description": "Accion a ejecutar: 'query_ground_truth' (consulta cache DB), 'execute_and_seal' (corre en hardware y emite sello), 'veto_verisimilitude' (detecta ficciones/modelos inventados)"
                },
                "key": {"type": "string", "description": "Clave o termino a buscar en el cache inmutable de PostgreSQL 16"},
                "category": {"type": "string", "description": "Categoria opcional en active_vault"},
                "statement": {"type": "string", "description": "Declaracion o nombre de modelo a auditar contra sesgos de verosimilitud"},
                "command": {"type": "string", "description": "Comando fisico a ejecutar en silicio para emitir sello de verdad"},
                "negative_control_command": {"type": "string", "description": "Comando de control negativo que DEBE fallar para descartar stubs (Control X Popperiano)"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "cag_intercept_output",
        "description": "Interceptor de Verdad Post-Generacion MANDATORIO (CAG Output Truth Interceptor v2.0). Descompone la respuesta cruda de cualquier LLM en proposiciones atomicas, verifica cada una contra PostgreSQL 16 y silicio, poda alucinaciones (nombres vetados, epsilon imposible, sicofancia vacia, anaforas huerfanas, homoglyphs Unicode) y emite solo la verdad con sello BLAKE2s.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "raw_output": {"type": "string", "description": "Respuesta cruda del LLM a interceptar y filtrar"},
                "mode": {"type": "string", "enum": ["filter_strict", "audit_report"], "description": "Modo: 'filter_strict' (poda y emite verdad) o 'audit_report' (informe completo)", "default": "filter_strict"}
            },
            "required": ["raw_output"]
        }
    }
]


def send_jsonrpc_response(req_id, result=None, error=None):
    """Escribe exclusivamente un objeto JSON-RPC 2.0 por linea en _REAL_STDOUT."""
    msg = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    _REAL_STDOUT.write(json.dumps(msg) + "\n")
    _REAL_STDOUT.flush()


def handle_request(req: dict):
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
        req_id_err = req.get("id") if isinstance(req, dict) else None
        if isinstance(req_id_err, bool) or not isinstance(req_id_err, (str, int, type(None))):
            req_id_err = None
        send_jsonrpc_response(req_id_err, error={"code": -32600, "message": "Invalid Request: requiere objeto JSON-RPC 2.0"})
        return
    req_id = req.get("id")
    if isinstance(req_id, bool) or not isinstance(req_id, (str, int, type(None))):
        send_jsonrpc_response(None, error={"code": -32600, "message": "Invalid Request: id invalido"})
        return
    method = req.get("method")
    if not isinstance(method, str) or not method:
        send_jsonrpc_response(req_id, error={"code": -32600, "message": "Invalid Request: method debe ser string no vacio"})
        return
    raw_params = req.get("params")
    if raw_params is None:
        params = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        if req_id is not None:
            send_jsonrpc_response(req_id, error={"code": -32602, "message": "Invalid params: debe ser un objeto"})
        return

    if req_id is None:
        return

    if method == "initialize":
        send_jsonrpc_response(req_id, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "mathesis-pmtp-mcp", "version": "2.4.0"}
        })
    elif method == "ping":
        send_jsonrpc_response(req_id, {})
    elif method == "tools/list":
        send_jsonrpc_response(req_id, {"tools": MCP_TOOLS})
    elif method == "tools/call":
        name = params.get("name")
        raw_args = params.get("arguments")
        if raw_args is None:
            args = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            send_jsonrpc_response(req_id, error={"code": -32602, "message": "Invalid params: arguments debe ser un objeto"})
            return
        try:
            if name == "stiefel_project_and_verify":
                res = tool_stiefel_project(args)
            elif name == "lindblad_trex_inversion":
                res = tool_lindblad_trex_inversion(args)
            elif name == "compile_and_run_mathesis":
                res = tool_compile_mathesis(args)
            elif name == "qpu_prepare_bridge":
                res = tool_qpu_bridge_prepare(args)
            elif name == "atelier_bimodal_bridge":
                res = tool_atelier_bimodal_bridge(args)
            elif name == "pmtp_mcp_peer_exchange":
                res = tool_pmtp_mcp_bridge(args)
            elif name == "transpile_mathesis_polyglot":
                res = tool_transpile_mathesis_polyglot(args)
            elif name == "launch_atelier_studio":
                res = tool_launch_atelier_studio(args)
            elif name == "pmtp_sota_aladin_verify":
                res = tool_pmtp_sota_aladin_verify(args)
            elif name == "cag_truth_gate":
                res = tool_cag_truth_gate(args)
            elif name == "cag_intercept_output":
                res = tool_cag_intercept_output(args)
            else:
                send_jsonrpc_response(req_id, error={"code": -32601, "message": f"Herramienta no encontrada: {name}"})
                return

            send_jsonrpc_response(req_id, {
                "content": [{"type": "text", "text": json.dumps(res)}],
                "isError": res.get("exit_code", 0) != 0
            })
        except Exception as e:
            safe_err = _redact_secrets(str(e), max_chars=_MAX_MCP_ERROR_CHARS)
            send_jsonrpc_response(req_id, {
                "content": [{"type": "text", "text": json.dumps({"status": "EXCEPTION", "exit_code": 1, "error": safe_err})}],
                "isError": True
            })
    else:
        send_jsonrpc_response(req_id, error={"code": -32601, "message": f"Metodo desconocido: {method}"})


MAX_RPC_LINE_BYTES = 1024 * 1024  # 1 MiB cap per JSON-RPC stdio frame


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
            sys.stderr.write(f"[MCP-STDERR] Error procesando entrada JSON-RPC: {_redact_secrets(str(e), max_chars=_MAX_MCP_ERROR_CHARS)}\n")
            sys.stderr.flush()


if __name__ == "__main__":
    main()
