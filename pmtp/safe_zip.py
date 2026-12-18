#!/usr/bin/env python3
"""
Safe ZIP verification and extraction helper for POLYDIM onboarding.

Mitigates TOCTOU (verify -> extract on the exact same open file handle),
Zip-Slip traversal (POSIX '/' and Windows '\\' segments, '..'), drive/UNC
prefixes, Alternate Data Streams (':'), POSIX symlinks/special files, and
Windows reparse points / junctions.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import stat
import zipfile
from pathlib import Path
from typing import BinaryIO, List

_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
_S_IFMT = 0o170000
_S_IFLNK = 0o120000
_S_IFREG = 0o100000
_S_IFDIR = 0o040000
_DRIVE_OR_UNC_RE = re.compile(r"^([A-Za-z]:|\\\\|//)")


class UnsafeArchiveError(ValueError):
    """Raised when a ZIP archive fails integrity or path-safety checks."""


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def compute_stream_sha256(stream: BinaryIO, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 over an open seekable binary stream without reopening."""
    stream.seek(0)
    h = hashlib.sha256()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        h.update(chunk)
    stream.seek(0)
    return h.hexdigest()


def validate_zip_member(info: zipfile.ZipInfo) -> List[str]:
    """Validate a single ZipInfo entry and return clean relative path parts."""
    raw_name = info.filename
    if not raw_name or "\x00" in raw_name:
        raise UnsafeArchiveError(f"Invalid empty or NUL member name: {raw_name!r}")
    if _DRIVE_OR_UNC_RE.match(raw_name):
        raise UnsafeArchiveError(f"Drive or UNC prefix forbidden in ZIP member: {raw_name!r}")
    if raw_name.startswith("/") or raw_name.startswith("\\"):
        raise UnsafeArchiveError(f"Absolute path forbidden in ZIP member: {raw_name!r}")
    if ":" in raw_name:
        raise UnsafeArchiveError(f"Colon / Windows ADS forbidden in ZIP member: {raw_name!r}")

    normalized = raw_name.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p != ""]
    if not parts:
        raise UnsafeArchiveError(f"Empty path parts for ZIP member: {raw_name!r}")
    for part in parts:
        if part in (".", ".."):
            raise UnsafeArchiveError(f"Dot/parent traversal forbidden in ZIP member: {raw_name!r}")

    # Check POSIX mode in upper 16 bits of external_attr
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    if unix_mode != 0:
        ftype = unix_mode & _S_IFMT
        if ftype == _S_IFLNK:
            raise UnsafeArchiveError(f"Symlink member forbidden in ZIP: {raw_name!r}")
        if ftype not in (0, _S_IFREG, _S_IFDIR):
            raise UnsafeArchiveError(f"Special file type {oct(ftype)} forbidden: {raw_name!r}")

    # Check Windows DOS/NTFS file attributes in lower byte of external_attr
    dos_attrs = info.external_attr & 0xFF
    if info.create_system in (0, 10, 14) and (dos_attrs & 0x0400):
        raise UnsafeArchiveError(f"Windows reparse point attribute forbidden: {raw_name!r}")
    # Also check bit 10 in lower 16 bits directly
    if (info.external_attr & _FILE_ATTRIBUTE_REPARSE_POINT) and info.create_system in (0, 10, 14):
        raise UnsafeArchiveError(f"Windows reparse point forbidden: {raw_name!r}")

    # Verify normalized POSIX path does not collapse upwards
    joined = posixpath.normpath("/".join(parts))
    if joined.startswith("/") or joined == ".." or joined.startswith("../"):
        raise UnsafeArchiveError(f"Normalized traversal detected: {raw_name!r}")

    return parts


def _ensure_safe_dir(dest_root: Path, rel_parts: List[str]) -> Path:
    cur = dest_root
    for part in rel_parts:
        cur = cur / part
        if cur.exists():
            if _is_reparse_or_symlink(cur):
                raise UnsafeArchiveError(f"Target path component is symlink/reparse point: {cur}")
            if not cur.is_dir():
                raise UnsafeArchiveError(f"Expected directory, found file: {cur}")
        else:
            cur.mkdir(mode=0o755, exist_ok=False)
    return cur


def safe_extract_zip(
    zip_path: Path | str,
    dest_dir: Path | str,
    expected_sha256: str | None = None,
    *,
    max_total_bytes: int = 256 * 1024 * 1024,
) -> dict:
    """
    Verify (on the exact open file handle) and safely extract a ZIP archive.

    Returns metadata including verified SHA-256 and extracted file count.
    """
    zpath = Path(zip_path)
    droot = Path(dest_dir)
    if _is_reparse_or_symlink(zpath):
        raise UnsafeArchiveError(f"Archive path itself is a symlink/reparse point: {zpath}")
    droot.mkdir(parents=True, exist_ok=True)
    if _is_reparse_or_symlink(droot):
        raise UnsafeArchiveError(f"Destination root is a symlink/reparse point: {droot}")
    droot_resolved = droot.resolve(strict=True)

    with open(zpath, "rb") as fp:
        actual_sha256 = compute_stream_sha256(fp)
        if expected_sha256 is not None:
            exp = expected_sha256.strip().lower()
            if actual_sha256 != exp:
                raise UnsafeArchiveError(
                    f"SHA-256 mismatch on {zpath.name}: expected {exp}, got {actual_sha256}"
                )

        extracted_files = 0
        total_written = 0
        with zipfile.ZipFile(fp, "r") as zf:
            infos = zf.infolist()
            # Pre-validate all members before writing anything to disk
            validated = [(info, validate_zip_member(info)) for info in infos]
            planned_total = sum(max(0, info.file_size) for info, _ in validated)
            if planned_total > max_total_bytes:
                raise UnsafeArchiveError(
                    f"Archive uncompressed size {planned_total} exceeds cap {max_total_bytes}"
                )

            for info, parts in validated:
                if info.is_dir() or info.filename.endswith(("/", "\\")):
                    _ensure_safe_dir(droot_resolved, parts)
                    continue

                parent_dir = _ensure_safe_dir(droot_resolved, parts[:-1])
                target = parent_dir / parts[-1]
                if _is_reparse_or_symlink(target):
                    raise UnsafeArchiveError(f"Target file is a symlink/reparse point: {target}")
                target_resolved_parent = parent_dir.resolve(strict=True)
                try:
                    target_resolved_parent.relative_to(droot_resolved)
                except ValueError as exc:
                    raise UnsafeArchiveError(f"Path escape detected for {target}") from exc

                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    while True:
                        buf = src.read(65536)
                        if not buf:
                            break
                        total_written += len(buf)
                        if total_written > max_total_bytes:
                            raise UnsafeArchiveError("Decompressed byte limit exceeded (zip bomb)")
                        dst.write(buf)
                extracted_files += 1

    return {
        "status": "OK",
        "sha256": actual_sha256,
        "extracted_files": extracted_files,
        "total_bytes": total_written,
        "dest_dir": str(droot_resolved),
    }
