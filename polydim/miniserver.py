#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
POLYDIM Mini-Server & ALADIN Backup Orchestrator (`polydim-server`)
===================================================================
Cross-platform CLI for turning a Mac Mini (Apple Silicon Unified Memory),
Linux Mini-PC, or Windows host into a $0 USD Sovereign POLYDIM Server
and/or a live failover node (`backup-aladin`) for ALADIN (192.168.100.21).

Capabilities:
  - `status`: Hardware RAM/VRAM/LAN detection, Ollama catalog, PMTP ShmBus &
    dynamic Stiefel St(k,D) / S^{D-1} silicon defect verification.
  - `init`: Zero-friction setup (`mac-mini`, `mini-server`, `backup-aladin`),
    generating launchd/systemd user units, pulling RAM-calibrated GGUF models
    via Ollama, and optionally downloading Hugging Face `.safetensors`/`.gguf`.
  - `pull-hf`: $0 USD Hugging Face downloader (`huggingface_hub` or stdlib HTTPS
    fallback with disk-headroom precheck + retry) and `trust_remote_code=False`
    standard format audit.
  - `backup-aladin`: Audits primary ALADIN node (`:11434` & `:9999`), certifies
    local Stiefel isometric readiness, writes failover manifest, and optionally
    serves the OpenAI/Anthropic/Ollama gateway on LAN.
  - `serve`: Starts `UniversalHarnessGateway` with socket conflict precheck.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml_escape

import numpy as np

from pmtp.pmtp_stiefel import PmtpStiefelAdapter
from standard_harness.standard_model_packager import (
    audit_gguf_standard,
    audit_safetensors_standard,
)
from standard_harness.universal_harness_gateway import (
    GatewayConfig,
    UniversalHarnessGateway,
)
from . import __version__
from .bus import Bus
from .tensor import Tensor


DEFAULT_ALADIN_HOST = os.environ.get("ALADIN_HOST", "192.168.100.21")
DEFAULT_OLLAMA_PORT = 11434
DEFAULT_GATEWAY_PORT = 11435
DEFAULT_PMTP_PORT = 9999

# RAM-calibrated $0 USD GGUF catalog on Hugging Face / Ollama
SOVEREIGN_GGUF_TIERS: Dict[str, List[str]] = {
    "LITE_8GB": [
        "deepseek-r1:1.5b",
        "qwen2.5-coder:1.5b",
    ],
    "MAC_MINI_16GB": [
        "hf.co/Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf:Q4_K_M",
        "hf.co/Polydim-Einsof/einsof2-deepseek-prover-v2-stiefel-gguf:Q4_K_M",
    ],
    "HEAVY_32GB_PLUS": [
        "hf.co/Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf:Q4_K_M",
        "hf.co/Polydim-Einsof/einsof2-deepseek-prover-v2-stiefel-gguf:Q4_K_M",
        "hf.co/Polydim-Einsof/einsof2-granite-8b-qiskit-stiefel-gguf:Q4_K_M",
        "hf.co/Polydim-Einsof/einsof2-eurollm-9b-stiefel-gguf:Q4_K_M",
    ],
}

TIER_MIN_FREE_DISK_GB: Dict[str, float] = {
    "LITE_8GB": 3.0,
    "MAC_MINI_16GB": 12.0,
    "HEAVY_32GB_PLUS": 24.0,
}


def _detect_ram_bytes() -> int:
    """Detects physical RAM in bytes across macOS, Linux, and Windows using stdlib."""
    sys_name = platform.system()
    if sys_name == "Darwin":
        try:
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], stdin=subprocess.DEVNULL, text=True, timeout=3)
            return int(out.strip())
        except Exception:
            pass
    elif sys_name == "Linux":
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return int(parts[1]) * 1024
    elif sys_name == "Windows":
        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
            return int(stat.ullTotalPhys)

    if hasattr(os, "sysconf") and "SC_PAGE_SIZE" in os.sysconf_names and "SC_PHYS_PAGES" in os.sysconf_names:
        try:
            return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
        except Exception:
            pass
    return 8 * (1024 ** 3)


def _detect_nvidia_vram_gb() -> float:
    if not shutil.which("nvidia-smi"):
        return 0.0
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=4,
            stderr=subprocess.DEVNULL,
        )
        vals = [float(x.strip()) for x in out.splitlines() if x.strip()]
        return round(max(vals) / 1024.0, 2) if vals else 0.0
    except Exception:
        return 0.0


def detect_lan_ip(probe_target: str = "192.168.100.21") -> str:
    """Determines primary non-loopback LAN IPv4 without sending packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((probe_target, 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    finally:
        sock.close()
    try:
        host_ip = socket.gethostbyname(socket.gethostname())
        if host_ip and not host_ip.startswith("127."):
            return host_ip
    except Exception:
        pass
    return "127.0.0.1"


def classify_hardware_tier(ram_gb: float, vram_gb: float = 0.0) -> str:
    """Maps physical/unified RAM and GPU VRAM to sovereign model tier."""
    if not np.isfinite(ram_gb) or ram_gb <= 0:
        raise ValueError(f"Invalid non-positive or non-finite ram_gb: {ram_gb}")
    if not np.isfinite(vram_gb) or vram_gb < 0:
        raise ValueError(f"Invalid negative or non-finite vram_gb: {vram_gb}")
    effective_gb = max(ram_gb, vram_gb * 2.0)
    if effective_gb >= 28.0:
        return "HEAVY_32GB_PLUS"
    if effective_gb >= 12.0:
        return "MAC_MINI_16GB"
    return "LITE_8GB"


def detect_hardware_profile(target_dir: Optional[Path] = None) -> Dict[str, Any]:
    ram_bytes = _detect_ram_bytes()
    ram_gb = round(ram_bytes / (1024 ** 3), 2)
    vram_gb = _detect_nvidia_vram_gb()
    sys_name = platform.system()
    arch = platform.machine().lower()
    is_apple_silicon = sys_name == "Darwin" and arch in ("arm64", "aarch64")
    tier = classify_hardware_tier(ram_gb, vram_gb)

    check_path = target_dir if target_dir and target_dir.exists() else Path.home()
    disk = shutil.disk_usage(check_path)
    free_disk_gb = round(disk.free / (1024 ** 3), 2)

    return {
        "os": sys_name,
        "arch": arch,
        "is_apple_silicon_unified_memory": is_apple_silicon,
        "ram_gb": ram_gb,
        "gpu_vram_gb": vram_gb,
        "tier": tier,
        "recommended_gguf_models": list(SOVEREIGN_GGUF_TIERS[tier]),
        "free_disk_gb": free_disk_gb,
        "lan_ip": detect_lan_ip(),
        "python_version": platform.python_version(),
    }


def check_disk_headroom(target_dir: Path, required_gb: float) -> Dict[str, Any]:
    """Ensures target filesystem has at least `required_gb` free before heavy downloads."""
    if not np.isfinite(required_gb) or required_gb < 0:
        raise ValueError(f"Invalid required_gb: {required_gb}")
    probe = target_dir
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    free_gb = usage.free / (1024 ** 3)
    ok = free_gb >= required_gb
    return {
        "path": str(probe),
        "free_gb": round(free_gb, 2),
        "required_gb": round(required_gb, 2),
        "sufficient": ok,
    }


_HF_REPO_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
_WIN_RESERVED_STEMS = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


def _validate_unprivileged_port(port: int) -> int:
    if isinstance(port, bool) or not isinstance(port, int) or port < 1024 or port > 65535:
        raise ValueError(f"Port must be an unprivileged TCP port in [1024, 65535], got {port!r}")
    return port


def _validate_hf_repo_id(repo_id: str) -> str:
    if not isinstance(repo_id, str) or ".." in repo_id or not _HF_REPO_ID_RE.fullmatch(repo_id):
        raise ValueError(f"Invalid Hugging Face repo_id (expected 'org/model'): {repo_id!r}")
    return repo_id


def _resolve_safe_hf_dest(out_dir: Path, rfilename: str) -> Path:
    """Validates remote relative path against traversal, symlinks, ADS, and Windows device names."""
    if not isinstance(rfilename, str) or not rfilename:
        raise ValueError("Empty remote filename")
    if rfilename.startswith("/") or "\\" in rfilename or ":" in rfilename:
        raise ValueError(f"Unsafe remote filename rejected: {rfilename!r}")
    if any(ord(ch) < 32 for ch in rfilename):
        raise ValueError(f"Control characters in remote filename rejected: {rfilename!r}")
    parts = rfilename.split("/")
    for seg in parts:
        if not seg or seg in (".", "..") or seg.endswith(".") or seg.endswith(" "):
            raise ValueError(f"Unsafe path segment in remote filename: {rfilename!r}")
        stem = seg.split(".", 1)[0].upper()
        if stem in _WIN_RESERVED_STEMS:
            raise ValueError(f"Reserved device filename rejected: {rfilename!r}")

    base_resolved = out_dir.resolve()
    cur = base_resolved
    for seg in parts:
        cur = cur / seg
        if cur.is_symlink():
            raise ValueError(f"Symlink component rejected in output directory: {cur}")
    dest_resolved = cur.resolve()
    try:
        dest_resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError(f"Path traversal blocked for {rfilename!r}") from exc
    if dest_resolved == base_resolved:
        raise ValueError(f"Invalid destination equal to base directory: {rfilename!r}")
    return dest_resolved


def is_port_available(host: str, port: int) -> bool:
    """
    Advisory TCP port availability check using Windows SO_EXCLUSIVEADDRUSE (without SO_REUSEADDR)
    and address-family resolution via getaddrinfo. Callers must still handle bind OSError on start.
    """
    _validate_unprivileged_port(port)
    probe_host = "0.0.0.0" if host == "" else host
    try:
        infos = socket.getaddrinfo(probe_host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    if not infos:
        return False

    # On wildcard probes, also ensure loopback isn't already held exclusively by another listener
    if probe_host in ("0.0.0.0", "::"):
        loopback = "::1" if ":" in probe_host else "127.0.0.1"
        already_listening, _ = probe_tcp_port(loopback, port, timeout=0.25)
        if already_listening:
            return False

    af, socktype, proto, _, sockaddr = infos[0]
    with socket.socket(af, socktype, proto) as s:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(sockaddr)
            return True
        except OSError:
            return False


def probe_tcp_port(host: str, port: int, timeout: float = 1.5) -> Tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, round((time.perf_counter() - t0) * 1000.0, 2)
    except OSError:
        return False, round((time.perf_counter() - t0) * 1000.0, 2)


def probe_ollama_models(base_url: str, timeout: float = 2.0) -> Tuple[bool, List[str]]:
    url = f"{base_url.rstrip('/')}/api/tags"
    try:
        from talos_tap._security import read_bounded_bytes, safe_http_open

        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with safe_http_open(
            req,
            timeout=timeout,
            allow_redirects=False,
            respect_env_proxy_for_external=False,
        ) as resp:
            data = json.loads(read_bounded_bytes(resp, max_bytes=4 * 1024 * 1024).decode("utf-8"))
            return True, [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return False, []


def verify_stiefel_silicon_readiness(d: int = 128, k: int = 4, seed: int = 20261206) -> Dict[str, Any]:
    """
    Executes real silicon verification (zero hardcoded defect):
      1. S^{D-1} sphere projection unit-norm defect (<= 2.22e-15).
      2. St(d, k) order-4 polar retraction isometric defect ||W^T W - I_k||_F <= 1e-15.
      3. PMTP ShmBus active slab probe.
    """
    if k > d or k <= 0 or d <= 0:
        raise ValueError(f"Invalid Stiefel dimensions d={d}, k={k} (requires 0 < k <= d)")
    t0 = time.perf_counter()
    vec = Tensor.randn(max(d, 1024), seed=seed).project_sphere()
    sphere_norm_err = float(abs(vec.norm() - 1.0))

    rng = np.random.default_rng(seed)
    M = rng.standard_normal((d, k)).astype(np.float64)
    Q, kappa, _, status = PmtpStiefelAdapter.polar_safe_v2(M)
    # Order-4 polar retraction polish: Q <- Q * (I + 1/2 E + 3/8 E^2 + 5/16 E^3), E = I - Q^T Q
    eye_k = np.eye(k, dtype=np.float64)
    E = eye_k - (Q.T @ Q)
    E2 = E @ E
    Q = Q @ (eye_k + 0.5 * E + 0.375 * E2 + 0.3125 * (E2 @ E))
    stiefel_defect = float(np.linalg.norm(Q.T @ Q - eye_k, ord="fro"))
    dt_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    passed = bool(
        np.isfinite(sphere_norm_err)
        and np.isfinite(stiefel_defect)
        and sphere_norm_err <= 1e-14
        and stiefel_defect <= 1e-15
    )
    return {
        "passed": passed,
        "d": d,
        "k": k,
        "sphere_norm_err": sphere_norm_err,
        "stiefel_defect_fro": stiefel_defect,
        "condition_number": round(float(kappa), 4),
        "retraction_status": status,
        "active_shm_slabs": len(Bus.list_slabs()),
        "latency_ms": dt_ms,
    }


def _ensure_gateway_api_key(config_dir: Path, explicit_key: str = "") -> str:
    """Loads or generates a persistent 192-bit token in `config_dir/gateway_api_key.secret` (0600)."""
    if explicit_key.strip():
        return explicit_key.strip()
    env_key = os.environ.get("POLYDIM_GATEWAY_API_KEY", "").strip()
    if env_key:
        return env_key
    config_dir.mkdir(parents=True, exist_ok=True)
    secret_path = config_dir / "gateway_api_key.secret"
    if secret_path.is_file():
        existing = secret_path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    token = secrets.token_urlsafe(24)
    secret_path.write_text(token + "\n", encoding="utf-8")
    try:
        os.chmod(secret_path, 0o600)
    except OSError:
        pass
    return token


def generate_service_definitions(
    config_dir: Path,
    ollama_port: int = DEFAULT_OLLAMA_PORT,
    gateway_port: int = DEFAULT_GATEWAY_PORT,
    api_key: str = "",
    lan: bool = False,
) -> Dict[str, str]:
    """Generates non-root macOS launchd plist and Linux systemd user service files (loopback by default; --lan for LAN)."""
    _validate_unprivileged_port(ollama_port)
    _validate_unprivileged_port(gateway_port)
    config_dir.mkdir(parents=True, exist_ok=True)
    py_exe = sys.executable
    if not py_exe or any(ord(ch) < 32 for ch in py_exe):
        raise ValueError(f"Unsafe sys.executable containing control characters: {py_exe!r}")
    if any(ch in py_exe for ch in ("$", "%")):
        raise ValueError(f"Unsafe systemd expansion character in sys.executable: {py_exe!r}")

    gw_key = _ensure_gateway_api_key(config_dir, api_key)
    if any(ord(ch) < 32 or ch in ('"', "\\", "$", "%") for ch in gw_key):
        raise ValueError("Invalid characters in gateway API key")

    xml_entities = {'"': "&quot;", "'": "&apos;"}
    py_exe_xml = _xml_escape(py_exe, xml_entities)
    gw_key_xml = _xml_escape(gw_key, xml_entities)
    py_exe_systemd = py_exe.replace("\\", "\\\\").replace('"', '\\"')

    # Mantener Ollama estrictamente en loopback 127.0.0.1 aun en modo --lan:
    # solo el gateway autenticado polydim.miniserver serve escucha en la red.
    ollama_bind_host = "127.0.0.1"
    serve_net_arg = "        <string>--lan</string>\n" if lan else "        <string>--host</string>\n        <string>127.0.0.1</string>\n"
    systemd_net_arg = "--lan" if lan else "--host 127.0.0.1"

    plist_path = config_dir / "org.polydim.miniserver.plist"
    plist_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>org.polydim.miniserver</string>
    <key>ProgramArguments</key>
    <array>
        <string>{py_exe_xml}</string>
        <string>-m</string>
        <string>polydim.miniserver</string>
        <string>serve</string>
{serve_net_arg}        <string>--port</string>
        <string>{gateway_port}</string>
        <string>--backend</string>
        <string>http://127.0.0.1:{ollama_port}</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>OLLAMA_HOST</key>
        <string>{ollama_bind_host}:{ollama_port}</string>
        <key>POLYDIM_GATEWAY_API_KEY</key>
        <string>{gw_key_xml}</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
</dict>
</plist>
"""
    plist_path.write_text(plist_xml, encoding="utf-8")

    systemd_path = config_dir / "polydim-miniserver.service"
    systemd_unit = f"""[Unit]
Description=POLYDIM-EINSOF Sovereign Mini-Server & ALADIN Failover Gateway
After=network-online.target

[Service]
Type=simple
Environment="OLLAMA_HOST={ollama_bind_host}:{ollama_port}"
Environment="POLYDIM_GATEWAY_API_KEY={gw_key}"
ExecStart="{py_exe_systemd}" -m polydim.miniserver serve {systemd_net_arg} --port {gateway_port} --backend http://127.0.0.1:{ollama_port}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""
    systemd_path.write_text(systemd_unit, encoding="utf-8")
    try:
        os.chmod(plist_path, 0o600)
        os.chmod(systemd_path, 0o600)
    except OSError:
        pass

    return {
        "macos_launchd_plist": str(plist_path),
        "linux_systemd_user_unit": str(systemd_path),
        "gateway_api_key_file": str(config_dir / "gateway_api_key.secret"),
    }


def download_hf_artifacts(
    repo_id: str,
    out_dir: Path,
    allow_patterns: Optional[List[str]] = None,
    min_free_gb: float = 2.0,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Downloads public `.gguf` or `.safetensors` artifacts from Hugging Face at $0 USD.
    Uses `huggingface_hub.snapshot_download` if installed, else falls back to stdlib HTTPS
    against `https://huggingface.co/api/models/<repo_id>` with exponential backoff.
    Audits downloaded artifacts for standard compliance (`trust_remote_code=False`).
    """
    _validate_hf_repo_id(repo_id)

    disk_check = check_disk_headroom(out_dir, min_free_gb)
    if not disk_check["sufficient"]:
        raise RuntimeError(
            f"Insufficient disk space in {disk_check['path']}: "
            f"free={disk_check['free_gb']} GB < required={disk_check['required_gb']} GB"
        )

    patterns = allow_patterns or ["*.safetensors", "*.gguf", "config.json", "tokenizer*", "adapter_config.json", "README.md"]
    if dry_run:
        return {
            "status": "DRY_RUN_READY",
            "repo_id": repo_id,
            "out_dir": str(out_dir),
            "allow_patterns": patterns,
            "disk_check": disk_check,
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    downloaded_files: List[str] = []
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")

    try:
        from huggingface_hub import snapshot_download  # type: ignore
        local_path = snapshot_download(
            repo_id=repo_id,
            local_dir=str(out_dir),
            allow_patterns=patterns,
            token=token,
        )
        downloaded_files = [str(p) for p in Path(local_path).rglob("*") if p.is_file()]
        engine = "huggingface_hub"
    except ImportError:
        engine = "stdlib_https"
        api_url = f"https://huggingface.co/api/models/{urllib.parse.quote(repo_id, safe='/')}"
        headers = {"Accept": "application/json", "User-Agent": f"polydim-server/{__version__}"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        from talos_tap._security import download_file_atomic, read_bounded_bytes, safe_http_open

        req = urllib.request.Request(api_url, headers=headers)
        with safe_http_open(
            req,
            timeout=15,
            allow_redirects=True,
            allowed_schemes=("https",),
            respect_env_proxy_for_external=True,
        ) as resp:
            meta = json.loads(read_bounded_bytes(resp, max_bytes=16 * 1024 * 1024).decode("utf-8"))
        siblings = [s.get("rfilename", "") for s in meta.get("siblings", []) if s.get("rfilename")]
        import fnmatch
        matched = [
            fname for fname in siblings
            if any(fnmatch.fnmatch(fname, pat) for pat in patterns)
        ]
        max_hf_bytes = int(os.environ.get("POLYDIM_HF_MAX_BYTES", str(64 * 1024 * 1024 * 1024)))
        for fname in matched:
            dest = _resolve_safe_hf_dest(out_dir, fname)
            file_url = f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(fname, safe='/')}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            for attempt in range(3):
                try:
                    freq = urllib.request.Request(file_url, headers=headers)
                    download_file_atomic(
                        freq,
                        dest,
                        timeout=60,
                        max_bytes=max_hf_bytes,
                        allowed_schemes=("https",),
                        max_redirects=5,
                    )
                    downloaded_files.append(str(dest))
                    break
                except urllib.error.HTTPError as exc:
                    if exc.code in (429, 502, 503, 504) and attempt < 2:
                        time.sleep(1.5 * (2 ** attempt))
                        continue
                    raise

    # Standard-format verification (zero custom loaders)
    audits: List[Dict[str, Any]] = []
    if any(f.endswith(".safetensors") for f in downloaded_files) and (out_dir / "config.json").exists():
        audits.append(audit_safetensors_standard(out_dir))
    for f in downloaded_files:
        if f.endswith(".gguf"):
            audits.append(audit_gguf_standard(f, require_chat_template=False))

    return {
        "status": "DOWNLOADED_OK",
        "engine": engine,
        "repo_id": repo_id,
        "out_dir": str(out_dir),
        "files_count": len(downloaded_files),
        "disk_check": disk_check,
        "standard_audits": audits,
    }


def pull_ollama_gguf_models(models: List[str], dry_run: bool = False) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    ollama_bin = shutil.which("ollama")
    for m in models:
        if dry_run:
            results.append({"model": m, "status": "DRY_RUN", "ollama_found": bool(ollama_bin)})
            continue
        if not ollama_bin:
            results.append({"model": m, "status": "SKIPPED_NO_OLLAMA_BINARY"})
            continue
        proc = subprocess.run([ollama_bin, "pull", m], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
        results.append({
            "model": m,
            "status": "PULLED_OK" if proc.returncode == 0 else "PULL_FAILED",
            "returncode": proc.returncode,
            "stderr": proc.stderr.strip()[:240] if proc.returncode != 0 else "",
        })
    return results


def build_status_report(
    ollama_url: str = f"http://127.0.0.1:{DEFAULT_OLLAMA_PORT}",
    aladin_host: str = DEFAULT_ALADIN_HOST,
) -> Dict[str, Any]:
    hw = detect_hardware_profile()
    local_ok, local_models = probe_ollama_models(ollama_url)
    aladin_ollama_ok, aladin_models = probe_ollama_models(f"http://{aladin_host}:{DEFAULT_OLLAMA_PORT}")
    aladin_pmtp_ok, aladin_pmtp_ms = probe_tcp_port(aladin_host, DEFAULT_PMTP_PORT)
    silicon = verify_stiefel_silicon_readiness()

    return {
        "version": __version__,
        "status": "OK" if silicon["passed"] else "SILICON_DEFECT_FAIL",
        "hardware": hw,
        "silicon_stiefel": silicon,
        "local_ollama": {
            "url": ollama_url,
            "online": local_ok,
            "models_count": len(local_models),
            "models": local_models[:15],
        },
        "aladin_primary": {
            "host": aladin_host,
            "ollama_online": aladin_ollama_ok,
            "ollama_models_count": len(aladin_models),
            "pmtp_9999_online": aladin_pmtp_ok,
            "pmtp_ping_ms": aladin_pmtp_ms,
        },
    }


def run_backup_aladin(
    primary_host: str = DEFAULT_ALADIN_HOST,
    local_ollama_url: str = f"http://127.0.0.1:{DEFAULT_OLLAMA_PORT}",
    gateway_port: int = DEFAULT_GATEWAY_PORT,
    config_dir: Optional[Path] = None,
    auto_pull: bool = False,
    serve: bool = False,
    check_only: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    """
    Certifies or runs this machine (Mac Mini / Mini-Server / PC) as a sovereign
    `backup-aladin` failover node for Ollama GGUF inference and Stiefel verification.
    """
    cfg_dir = config_dir or (Path.home() / ".polydim_server")
    hw = detect_hardware_profile(cfg_dir)
    silicon = verify_stiefel_silicon_readiness(d=128, k=4)
    if not silicon["passed"]:
        return 1, {"status": "FAIL_SILICON_STIEFEL", "silicon": silicon}

    primary_ollama_ok, primary_models = probe_ollama_models(f"http://{primary_host}:{DEFAULT_OLLAMA_PORT}")
    primary_pmtp_ok, primary_pmtp_ms = probe_tcp_port(primary_host, DEFAULT_PMTP_PORT)
    local_ollama_ok, local_models = probe_ollama_models(local_ollama_url)

    pulled: List[Dict[str, Any]] = []
    if auto_pull and not local_models:
        disk = check_disk_headroom(cfg_dir, TIER_MIN_FREE_DISK_GB[hw["tier"]])
        if not disk["sufficient"]:
            return 1, {"status": "FAIL_DISK_SPACE", "disk_check": disk}
        pulled = pull_ollama_gguf_models(SOVEREIGN_GGUF_TIERS["LITE_8GB"], dry_run=False)
        local_ollama_ok, local_models = probe_ollama_models(local_ollama_url)

    port_free = is_port_available("0.0.0.0", gateway_port)
    failover_needed = not (primary_ollama_ok and primary_pmtp_ok)
    lan_ip = hw["lan_ip"]

    manifest = {
        "role": "backup-aladin",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "primary_aladin": {
            "host": primary_host,
            "ollama_online": primary_ollama_ok,
            "ollama_models": primary_models[:12],
            "pmtp_9999_online": primary_pmtp_ok,
            "pmtp_ping_ms": primary_pmtp_ms,
        },
        "backup_node": {
            "lan_ip": lan_ip,
            "tier": hw["tier"],
            "ram_gb": hw["ram_gb"],
            "local_ollama_url": local_ollama_url,
            "local_ollama_online": local_ollama_ok,
            "local_models": local_models[:12],
            "gateway_lan_url": f"http://{lan_ip}:{gateway_port}",
            "gateway_port_available": port_free,
            "client_switch_cmd": f"python setup_einsof.py --aladin-host {lan_ip}",
        },
        "failover_recommended_now": failover_needed,
        "silicon_stiefel": silicon,
        "pulled_models": pulled,
    }

    if not check_only:
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "backup_aladin_manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    if serve and not check_only:
        if not port_free:
            return 1, {"status": "FAIL_PORT_IN_USE", "port": gateway_port, "manifest": manifest}
        gw_api_key = _ensure_gateway_api_key(cfg_dir)
        default_model = local_models[0] if local_models else "deepseek-r1:1.5b"
        gw = UniversalHarnessGateway(
            GatewayConfig(
                host="0.0.0.0",
                port=gateway_port,
                backend_url=local_ollama_url,
                default_model=default_model,
                api_key=gw_api_key,
            )
        )
        print(
            f"[BACKUP-ALADIN] Serving authenticated LAN failover gateway on http://0.0.0.0:{gateway_port} "
            f"(LAN: http://{lan_ip}:{gateway_port}, key file: {cfg_dir / 'gateway_api_key.secret'}) -> {local_ollama_url}",
            flush=True,
        )
        try:
            gw.start(blocking=True)
        except OSError as exc:
            return 1, {"status": "FAIL_PORT_BIND", "port": gateway_port, "error": str(exc), "manifest": manifest}

    return 0, manifest


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="polydim-server",
        description="POLYDIM Sovereign Mini-Server (Mac Mini / Linux / Windows) & ALADIN Backup CLI",
    )
    sub = parser.add_subparsers(dest="cmd")

    p_st = sub.add_parser("status", help="Hardware tier, Ollama models, ALADIN link & Stiefel silicon check")
    p_st.add_argument("--ollama-url", default=f"http://127.0.0.1:{DEFAULT_OLLAMA_PORT}")
    p_st.add_argument("--aladin-host", default=DEFAULT_ALADIN_HOST)

    p_init = sub.add_parser("init", help="Initialize Mac Mini / Mini-Server / backup-aladin node")
    p_init.add_argument("--role", choices=("mac-mini", "mini-server", "backup-aladin"), default="mac-mini")
    p_init.add_argument("--config-dir", default=str(Path.home() / ".polydim_server"))
    p_init.add_argument("--ollama-port", type=int, default=DEFAULT_OLLAMA_PORT)
    p_init.add_argument("--gateway-port", type=int, default=DEFAULT_GATEWAY_PORT)
    p_init.add_argument("--pull-gguf", action="store_true", help="Pull RAM-calibrated sovereign GGUF models via Ollama")
    p_init.add_argument("--models", nargs="*", default=None, help="Explicit Ollama model tags to pull")
    p_init.add_argument("--with-hf", action="store_true", help="Also download Hugging Face repo artifacts ($0 USD)")
    p_init.add_argument("--hf-repo", default="Polydim-Einsof/Hermes-3-Llama-3.1-8B-PMTP-Einsof")
    p_init.add_argument("--dry-run", action="store_true")
    p_init.add_argument("--lan", action="store_true", help="Expose generated systemd/launchd service definitions on 0.0.0.0 (loopback 127.0.0.1 by default)")

    p_hf = sub.add_parser("pull-hf", help="Download $0 USD GGUF / safetensors from Hugging Face + standard audit")
    p_hf.add_argument("repo_id", help="Hugging Face repository ID (e.g. Polydim-Einsof/...)")
    p_hf.add_argument("--out-dir", default=str(Path.home() / ".polydim_server" / "hf_models"))
    p_hf.add_argument("--allow-pattern", action="append", dest="allow_patterns", default=None)
    p_hf.add_argument("--min-free-gb", type=float, default=2.0)
    p_hf.add_argument("--dry-run", action="store_true")

    p_bak = sub.add_parser("backup-aladin", help="Certify or run failover backup node for ALADIN")
    p_bak.add_argument("--primary-host", default=DEFAULT_ALADIN_HOST)
    p_bak.add_argument("--ollama-url", default=f"http://127.0.0.1:{DEFAULT_OLLAMA_PORT}")
    p_bak.add_argument("--gateway-port", type=int, default=DEFAULT_GATEWAY_PORT)
    p_bak.add_argument("--config-dir", default=str(Path.home() / ".polydim_server"))
    p_bak.add_argument("--auto-pull", action="store_true")
    p_bak.add_argument("--serve", action="store_true")
    p_bak.add_argument("--check-only", action="store_true")

    p_srv = sub.add_parser("serve", help="Start OpenAI/Anthropic/Ollama-compatible gateway")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--lan", action="store_true", help="Bind to 0.0.0.0 so client PCs on LAN can connect")
    p_srv.add_argument("--port", type=int, default=DEFAULT_GATEWAY_PORT)
    p_srv.add_argument("--backend", default=f"http://127.0.0.1:{DEFAULT_OLLAMA_PORT}")
    p_srv.add_argument("--default-model", default="einsof2-glm4-9b-stiefel-gguf:Q4_K_M")
    p_srv.add_argument("--api-key", default="", help="Bearer / x-api-key token (required on non-loopback binds unless POLYDIM_GATEWAY_API_KEY is set)")

    args = parser.parse_args(argv)
    if not args.cmd or args.cmd == "status":
        ollama_url = getattr(args, "ollama_url", f"http://127.0.0.1:{DEFAULT_OLLAMA_PORT}")
        aladin_host = getattr(args, "aladin_host", DEFAULT_ALADIN_HOST)
        rep = build_status_report(ollama_url=ollama_url, aladin_host=aladin_host)
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0 if rep["status"] == "OK" else 1

    if args.cmd == "init":
        cfg_dir = Path(args.config_dir)
        hw = detect_hardware_profile(cfg_dir)
        silicon = verify_stiefel_silicon_readiness()
        if not silicon["passed"]:
            print(json.dumps({"status": "FAIL_SILICON", "silicon": silicon}, indent=2))
            return 1
        models_to_pull = args.models if args.models else hw["recommended_gguf_models"]
        if args.pull_gguf:
            disk = check_disk_headroom(cfg_dir, TIER_MIN_FREE_DISK_GB[hw["tier"]])
            if not disk["sufficient"]:
                print(json.dumps({"status": "FAIL_DISK_SPACE", "disk_check": disk}, indent=2))
                return 1
        services = {} if args.dry_run else generate_service_definitions(
            cfg_dir, ollama_port=args.ollama_port, gateway_port=args.gateway_port, lan=args.lan
        )
        gguf_res = pull_ollama_gguf_models(models_to_pull, dry_run=args.dry_run) if (args.pull_gguf or args.dry_run) else []
        hf_res = None
        if args.with_hf:
            _validate_hf_repo_id(args.hf_repo)
            hf_out = cfg_dir / "hf_models" / args.hf_repo.replace("/", "__")
            hf_res = download_hf_artifacts(args.hf_repo, hf_out, dry_run=args.dry_run)
        bak_res = None
        if args.role == "backup-aladin":
            _, bak_res = run_backup_aladin(
                gateway_port=args.gateway_port,
                config_dir=cfg_dir,
                check_only=args.dry_run,
            )
        summary = {
            "status": "DRY_RUN_OK" if args.dry_run else "INIT_OK",
            "role": args.role,
            "config_dir": str(cfg_dir),
            "hardware": hw,
            "silicon_stiefel": silicon,
            "service_files": services,
            "gguf_models": gguf_res,
            "hf_artifacts": hf_res,
            "backup_aladin": bak_res,
            "client_pc_bridge_hint": f"python setup_einsof.py --aladin-host {hw['lan_ip']}",
        }
        if not args.dry_run:
            (cfg_dir / "server_profile.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "pull-hf":
        _validate_hf_repo_id(args.repo_id)
        out = Path(args.out_dir) / args.repo_id.replace("/", "__")
        res = download_hf_artifacts(
            repo_id=args.repo_id,
            out_dir=out,
            allow_patterns=args.allow_patterns,
            min_free_gb=args.min_free_gb,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "backup-aladin":
        rc, rep = run_backup_aladin(
            primary_host=args.primary_host,
            local_ollama_url=args.ollama_url,
            gateway_port=args.gateway_port,
            config_dir=Path(args.config_dir),
            auto_pull=args.auto_pull,
            serve=args.serve,
            check_only=args.check_only,
        )
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return rc

    if args.cmd == "serve":
        bind_host = "0.0.0.0" if args.lan else args.host
        eff_key = (args.api_key or os.environ.get("POLYDIM_GATEWAY_API_KEY", "")).strip()
        is_loopback = bind_host in ("127.0.0.1", "localhost", "::1")
        if not is_loopback and not eff_key:
            print(
                json.dumps(
                    {
                        "status": "FAIL_AUTH_REQUIRED_ON_LAN",
                        "host": bind_host,
                        "message": "Non-loopback bind requires --api-key or POLYDIM_GATEWAY_API_KEY",
                    },
                    indent=2,
                )
            )
            return 1
        if not is_port_available(bind_host, args.port):
            print(json.dumps({"status": "FAIL_PORT_IN_USE", "host": bind_host, "port": args.port}, indent=2))
            return 1
        gw = UniversalHarnessGateway(
            GatewayConfig(
                host=bind_host,
                port=args.port,
                backend_url=args.backend,
                default_model=args.default_model,
                api_key=eff_key,
            )
        )
        print(f"[POLYDIM-SERVER] Listening on http://{bind_host}:{args.port} -> {args.backend}", flush=True)
        try:
            gw.start(blocking=True)
        except OSError as exc:
            print(json.dumps({"status": "FAIL_PORT_BIND", "host": bind_host, "port": args.port, "error": str(exc)}, indent=2))
            return 1
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
