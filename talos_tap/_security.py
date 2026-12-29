#!/usr/bin/env python3
"""Fail-closed transport, URL allowlist, bounded HTTP reader, and path containment helpers.

Closes Red-Team P0 findings H-02 (path traversal / exfiltration), H-03 (SSRF / file:// / redirects),
and H-06 (unbounded HTTP response / error body reads) across `talos_tap`.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import stat
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

MAX_HTTP_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB cumulative ceiling
MAX_HTTP_ERROR_BYTES = 4096
MAX_SOURCE_FILE_BYTES = 16 * 1024 * 1024  # 16 MiB
MAX_MCP_ERROR_CHARS = 500
_READ_CHUNK_BYTES = 65536
_SUITE_ROOT = Path(__file__).resolve().parent.parent

_REDACT_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk-or-v1-[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bsk-[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bGOCSPX-[0-9A-Za-z\-_]{16,}\b"),
    re.compile(r"\bAQ\.[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bgh[pousr]_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bgithub_pat_[0-9A-Za-z_]{20,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bhf_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b"),
    re.compile(r"\bglpat-[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bpplx-[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bgsk_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bcsk-[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bKGAT_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\b[0-9a-f]{32}\.[0-9A-Za-z]{14,}\b"),
    re.compile(r"\bBearer\s+[0-9A-Za-z\.\-_]{24,}\b", re.IGNORECASE),
)


def redact_secrets(text: str, *, max_chars: Optional[int] = None) -> str:
    """Redact known credential patterns from logs, HTTP errors, and MCP error replies."""
    out = str(text)
    for pat in _REDACT_SECRET_PATTERNS:
        out = pat.sub("[REDACTED_SECRET]", out)
    if max_chars is not None and len(out) > max_chars:
        out = out[:max_chars] + "...[truncated]"
    return out


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed redirect blocker to prevent SSRF bounce to disallowed origins."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise ValueError(f"HTTP redirect blocked (status={code})")


def build_no_redirect_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirectHandler())


def _default_port(scheme: str) -> int:
    if scheme == "http":
        return 80
    if scheme == "https":
        return 443
    raise ValueError(f"Disallowed URL scheme: {scheme!r}")


def _parse_origin(raw_url: str, *, allow_root_path: bool = True) -> Tuple[str, str, int, str]:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("URL must be a non-empty string")
    cleaned = raw_url.strip()
    parts = urlsplit(cleaned)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Disallowed URL scheme: {scheme!r}; only http/https allowed")
    if parts.username is not None or parts.password is not None:
        raise ValueError("URL userinfo credentials are not allowed")
    if parts.query or parts.fragment:
        raise ValueError("URL query/fragment is not allowed for base origin")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL missing hostname")
    try:
        port = parts.port if parts.port is not None else _default_port(scheme)
    except ValueError as exc:
        raise ValueError(f"Invalid URL port: {exc}") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"URL port out of range: {port}")
    if allow_root_path and parts.path not in ("", "/"):
        raise ValueError(f"Unexpected path component on base origin: {parts.path!r}")
    host_fmt = f"[{host}]" if ":" in host else host
    canonical = f"{scheme}://{host_fmt}:{port}"
    return scheme, host, port, canonical


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(ip_obj.is_unspecified or ip_obj.is_link_local or ip_obj.is_multicast)


def _check_host_ips(host: str, port: int) -> None:
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        # Hostname: resolve best-effort and reject forbidden link-local/unspecified targets.
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            return
        for info in infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            try:
                resolved_ip = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
            except ValueError:
                continue
            if _is_forbidden_ip(resolved_ip):
                raise ValueError(f"Resolved IP {resolved_ip} is disallowed (link-local/unspecified/multicast)")
        return
    if _is_forbidden_ip(ip_obj):
        raise ValueError(f"IP address {ip_obj} is disallowed (link-local/unspecified/multicast)")


def get_allowed_ollama_origins(extra_origins: Optional[Iterable[str]] = None) -> Set[Tuple[str, str, int]]:
    candidates: List[str] = [
        "http://192.168.100.21:11434",
        "http://127.0.0.1:11434",
        "http://localhost:11434",
    ]
    for env_key in ("TALOS_OLLAMA_URL", "EINSOF_OLLAMA_URL"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(val)
    extra_env = os.environ.get("TALOS_ALLOWED_OLLAMA_ORIGINS", "").strip()
    if extra_env:
        candidates.extend(x.strip() for x in extra_env.split(",") if x.strip())
    if extra_origins:
        candidates.extend(x.strip() for x in extra_origins if x and x.strip())

    allowed: Set[Tuple[str, str, int]] = set()
    for raw in candidates:
        try:
            scheme, host, port, _canonical = _parse_origin(raw, allow_root_path=True)
            allowed.add((scheme, host, port))
        except ValueError:
            continue
    return allowed


def validate_ollama_url(
    raw_url: str,
    *,
    allowed_origins: Optional[Set[Tuple[str, str, int]]] = None,
) -> str:
    """Validate an Ollama base URL against strict scheme, origin allowlist, no-userinfo, and IP checks."""
    scheme, host, port, canonical = _parse_origin(raw_url, allow_root_path=True)
    allow = allowed_origins if allowed_origins is not None else get_allowed_ollama_origins()
    if (scheme, host, port) not in allow:
        raise ValueError(f"Ollama origin not in allowlist: {canonical}")
    _check_host_ips(host, port)
    return canonical


def validate_ollama_api_path(path: str) -> str:
    if not isinstance(path, str) or not path.startswith("/api/"):
        raise ValueError(f"Ollama API path must start with '/api/', got {path!r}")
    if ".." in path or "?" in path or "#" in path or "\\" in path:
        raise ValueError(f"Invalid Ollama API path: {path!r}")
    return path


def read_bounded_bytes(resp: Any, max_bytes: int = MAX_HTTP_RESPONSE_BYTES) -> bytes:
    """Read an HTTP response stream with early Content-Length rejection and cumulative byte cap."""
    headers = getattr(resp, "headers", None)
    if headers is not None:
        cl_raw = headers.get("Content-Length")
        if cl_raw is not None:
            try:
                cl = int(str(cl_raw).strip())
            except ValueError as exc:
                raise ValueError(f"Invalid Content-Length header: {cl_raw!r}") from exc
            if cl < 0:
                raise ValueError(f"Negative Content-Length header: {cl}")
            if cl > max_bytes:
                raise ValueError(f"HTTP Content-Length {cl} exceeds limit {max_bytes}")

    buf = bytearray()
    while True:
        remaining = max_bytes - len(buf)
        chunk = resp.read(min(_READ_CHUNK_BYTES, remaining + 1))
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise ValueError(f"HTTP response body exceeded limit {max_bytes} bytes")
    return bytes(buf)


def read_bounded_http_json(resp: Any, max_bytes: int = MAX_HTTP_RESPONSE_BYTES) -> Dict[str, Any]:
    raw = read_bounded_bytes(resp, max_bytes=max_bytes)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object from HTTP endpoint, got {type(data).__name__}")
    return data


def read_bounded_error(exc: urllib.error.HTTPError, max_bytes: int = MAX_HTTP_ERROR_BYTES) -> str:
    try:
        raw = read_bounded_bytes(exc, max_bytes=max_bytes)
    except ValueError:
        return f"<error body exceeded {max_bytes} bytes>"
    except OSError:
        return "<unreadable error body>"
    return redact_secrets(raw.decode("utf-8", errors="replace"), max_chars=400)


def get_allowed_source_roots(extra_roots: Optional[Sequence[Path]] = None) -> List[Path]:
    roots: List[Path] = []
    if extra_roots is not None:
        for r in extra_roots:
            roots.append(Path(r).resolve())
        return roots

    env_val = os.environ.get("TALOS_ALLOWED_SOURCE_ROOTS") or os.environ.get("EINSOF_ALLOWED_SOURCE_ROOTS")
    if env_val:
        for part in env_val.split(os.pathsep):
            part = part.strip()
            if part:
                roots.append(Path(part).resolve())
    else:
        roots.append(_SUITE_ROOT.resolve())
    return roots


def _has_symlink_component(path: Path, stop_at: Path) -> bool:
    cur = path
    while True:
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
        if cur == stop_at or cur.parent == cur:
            break
        cur = cur.parent
    return False


def validate_source_path(
    source_path: str,
    *,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> Path:
    """Validate that source_path resolves cleanly inside an allowed root with no symlinks."""
    if not isinstance(source_path, str) or not source_path.strip():
        raise ValueError("source_path must be a non-empty string")
    if "\x00" in source_path:
        raise ValueError("source_path contains null byte")

    raw_path = Path(source_path)
    roots = get_allowed_source_roots(allowed_roots)
    if not roots:
        raise ValueError("No allowed source roots configured")

    if raw_path.is_absolute():
        abs_cand = raw_path
    else:
        abs_cand = roots[0] / raw_path

    # Reject explicit symlink leaf or traversal before resolving
    if abs_cand.is_symlink():
        raise ValueError(f"Symlink source_path is disallowed: {source_path!r}")

    resolved = abs_cand.resolve(strict=False)
    matched_root: Optional[Path] = None
    for root in roots:
        if resolved.is_relative_to(root):
            matched_root = root
            break
    if matched_root is None:
        raise ValueError(f"source_path escapes allowed roots: {source_path!r}")

    if _has_symlink_component(abs_cand, matched_root):
        raise ValueError(f"Symlink component in source_path is disallowed: {source_path!r}")

    if not resolved.exists() or not resolved.is_file():
        raise FileNotFoundError(f"source_path not found or not a regular file: {source_path}")
    return resolved


def read_regular_file_bytes(
    source_path: str,
    *,
    allowed_roots: Optional[Sequence[Path]] = None,
    max_bytes: int = MAX_SOURCE_FILE_BYTES,
) -> Tuple[Path, bytes]:
    """Open validated source_path with O_NOFOLLOW (when available) and enforce regular-file & size limits."""
    resolved = validate_source_path(source_path, allowed_roots=allowed_roots)
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(resolved), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"source_path is not a regular file: {resolved}")
        if st.st_size > max_bytes:
            raise ValueError(f"source_path exceeds max size {max_bytes} bytes: {st.st_size}")
        chunks: List[bytes] = []
        total = 0
        while True:
            data = os.read(fd, _READ_CHUNK_BYTES)
            if not data:
                break
            total += len(data)
            if total > max_bytes:
                raise ValueError(f"source_path grew beyond max size {max_bytes} bytes while reading")
            chunks.append(data)
        return resolved, b"".join(chunks)
    finally:
        os.close(fd)
