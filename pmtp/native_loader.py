"""
Centralized fail-closed native shared-library loader (Deep Council 2026-12-21, Item 2A Phase 0+1).

Guarantees:
- Resolves canonical absolute path (symlinks resolved) before verification.
- Supports detached/external manifest root-of-trust via `PMTP_NATIVE_MANIFEST_PATH`
  (separating manifest trust from writable binary directories).
- Single-read verification via `os.open` (`O_NOFOLLOW` on POSIX) + `os.fstat`
  (regular file check + POSIX non-world-writable check) + SHA-256 over the exact bytes read,
  compared in constant time (`hmac.compare_digest`).
- Optional `stage_verified_copy=True` writes the verified bytes into a private temp file
  (`0o700` on POSIX) before loading, eliminating path-swap TOCTOU races between hash and load.
- Optional Windows Authenticode gate (`require_authenticode=True` or `PMTP_REQUIRE_AUTHENTICODE=1`)
  via `wintrust.dll!WinVerifyTrust` (fail-closed if unsigned or untrusted).
- Uses Windows safe DLL search flags (`LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS`).
- Explicitly excludes `ctypes.CDLL(None)` (process/libc image) — never pass `None` here.
"""
from __future__ import annotations

import atexit
import ctypes
import hashlib
import hmac
import json
import os
import stat
import sys
import tempfile
import warnings
from pathlib import Path
from typing import Optional

_SUITE_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_MANIFEST = Path(__file__).resolve().parent / "native_manifest.json"
_STAGED_TEMP_FILES: list[Path] = []


def _cleanup_staged_files() -> None:
    for p in _STAGED_TEMP_FILES:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


atexit.register(_cleanup_staged_files)


def _read_and_hash_nofail(path: Path, *, strict: bool = False) -> tuple[Optional[bytes], str, str]:
    """Read target once with symlink-refusal (POSIX O_NOFOLLOW) and fstat safety checks."""
    flags = os.O_RDONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        msg = f"Refusing to open native library ({path}): {exc}"
        if strict:
            raise PermissionError(msg) from exc
        return None, "", msg
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            msg = f"Native library is not a regular file: {path}"
            if strict:
                raise PermissionError(msg)
            return None, "", msg
        if os.name != "nt" and (st.st_mode & 0o002):
            msg = f"Refusing world-writable native library: {path} (mode={oct(st.st_mode)})"
            if strict:
                raise PermissionError(msg)
            return None, "", msg
        chunks: list[bytes] = []
        h = hashlib.sha256()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
            h.update(chunk)
        return b"".join(chunks), h.hexdigest().lower(), "OK"
    finally:
        os.close(fd)


def _verify_windows_authenticode(path: Path) -> tuple[bool, str]:
    """Fail-closed Windows Authenticode check using PowerShell Get-AuthenticodeSignature only when opted in."""
    if sys.platform != "win32":
        return True, "SKIP_NON_WIN32"
    import subprocess
    ps_cmd = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:PMTP_AUTH_TARGET; "
        "if ($s.Status -eq 'Valid') { 'VALID' } else { 'INVALID:' + $s.Status }"
    )
    env = dict(os.environ)
    env["PMTP_AUTH_TARGET"] = str(path)
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
            env=env,
            shell=False,
        )
        out = (res.stdout or "").strip()
        if res.returncode == 0 and out == "VALID":
            return True, "VALID"
        return False, out or f"Authenticode check failed (rc={res.returncode})"
    except Exception as exc:
        return False, f"Authenticode verification error: {exc}"


def _resolve_manifest_path(manifest_path: Optional[os.PathLike[str] | str]) -> Path:
    if manifest_path:
        return Path(manifest_path).resolve(strict=False)
    env_override = os.environ.get("PMTP_NATIVE_MANIFEST_PATH", "").strip()
    if env_override:
        return Path(env_override).resolve(strict=False)
    return _DEFAULT_MANIFEST


def _lookup_expected_sha256(manifest: dict, resolved: Path) -> Optional[str]:
    candidates = [resolved.name]
    try:
        rel = resolved.relative_to(_SUITE_ROOT).as_posix()
        candidates.insert(0, rel)
    except ValueError:
        pass
    for key in candidates:
        val = manifest.get(key)
        if isinstance(val, str) and len(val) == 64:
            return val.lower()
    return None


def _verify_native_internal(
    lib_path: os.PathLike[str] | str,
    manifest_path: Optional[os.PathLike[str] | str] = None,
    *,
    strict: bool = False,
    require_authenticode: Optional[bool] = None,
) -> tuple[bool, Path, Optional[bytes], str]:
    if lib_path is None:
        raise ValueError("verify_native_sha256 excludes ctypes.CDLL(None) process image loads.")
    resolved = Path(lib_path).resolve(strict=False)
    if not resolved.is_file():
        msg = f"Native library not found: {resolved}"
        if strict:
            raise FileNotFoundError(msg)
        return False, resolved, None, msg

    mpath = _resolve_manifest_path(manifest_path)
    if not mpath.is_file():
        msg = f"Native SHA-256 manifest missing: {mpath}"
        if strict:
            raise PermissionError(msg)
        warnings.warn(msg, RuntimeWarning)
        return False, resolved, None, msg

    try:
        with open(mpath, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except Exception as exc:
        msg = f"Invalid native SHA-256 manifest ({mpath}): {exc}"
        if strict:
            raise PermissionError(msg) from exc
        warnings.warn(msg, RuntimeWarning)
        return False, resolved, None, msg

    if not isinstance(manifest, dict):
        msg = f"Manifest must be a JSON object: {mpath}"
        if strict:
            raise PermissionError(msg)
        return False, resolved, None, msg

    expected = _lookup_expected_sha256(manifest, resolved)
    if expected is None:
        msg = f"Missing or malformed SHA-256 entry for {resolved.name} in {mpath}"
        if strict:
            raise PermissionError(msg)
        warnings.warn(msg, RuntimeWarning)
        return False, resolved, None, msg

    data, actual, read_msg = _read_and_hash_nofail(resolved, strict=strict)
    if data is None:
        return False, resolved, None, read_msg
    if not hmac.compare_digest(actual, expected):
        msg = f"SHA-256 mismatch for {resolved.name}: expected={expected}, actual={actual}"
        if strict:
            raise PermissionError(msg)
        warnings.warn(msg, RuntimeWarning)
        return False, resolved, None, msg

    enforce_auth = (
        require_authenticode
        if require_authenticode is not None
        else os.environ.get("PMTP_REQUIRE_AUTHENTICODE", "").strip() == "1"
    )
    if enforce_auth:
        auth_ok, auth_msg = _verify_windows_authenticode(resolved)
        if not auth_ok:
            msg = f"Authenticode check rejected {resolved.name}: {auth_msg}"
            if strict:
                raise PermissionError(msg)
            warnings.warn(msg, RuntimeWarning)
            return False, resolved, None, msg

    return True, resolved, data, "OK"


def verify_native_sha256(
    lib_path: os.PathLike[str] | str,
    manifest_path: Optional[os.PathLike[str] | str] = None,
    *,
    strict: bool = False,
    require_authenticode: Optional[bool] = None,
) -> tuple[bool, Path, str]:
    """Resolve `lib_path`, read once (`O_NOFOLLOW` on POSIX), and verify SHA-256 against manifest."""
    ok, resolved, _data, reason = _verify_native_internal(
        lib_path, manifest_path, strict=strict, require_authenticode=require_authenticode
    )
    return ok, resolved, reason


def load_verified_cdll(
    lib_path: os.PathLike[str] | str,
    manifest_path: Optional[os.PathLike[str] | str] = None,
    *,
    strict: bool = True,
    stage_verified_copy: bool = False,
    require_authenticode: Optional[bool] = None,
) -> Optional[ctypes.CDLL]:
    """
    Fail-closed SHA-256 verified `ctypes.CDLL` loader with Windows safe search flags.

    When `stage_verified_copy=True`, loads the exact verified byte snapshot from a private
    temp file (mitigating verify-then-load TOCTOU path swaps on self-contained libraries).
    """
    ok, resolved, data, _reason = _verify_native_internal(
        lib_path, manifest_path, strict=strict, require_authenticode=require_authenticode
    )
    if not ok or data is None:
        return None
    target = resolved
    if stage_verified_copy:
        suffix = resolved.suffix or ".bin"
        fd, tmp_name = tempfile.mkstemp(prefix="pmtp_verified_", suffix=suffix)
        tmp_path = Path(tmp_name)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        if os.name != "nt":
            os.chmod(tmp_path, 0o700)
        _STAGED_TEMP_FILES.append(tmp_path)
        target = tmp_path
    if sys.platform == "win32":
        # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR (0x100) | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS (0x1000)
        winmode = 0x00000100 | 0x00001000
        return ctypes.CDLL(str(target), winmode=winmode)
    return ctypes.CDLL(str(target))
