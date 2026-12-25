#!/usr/bin/env python3
"""
Safe ZIP verification and extraction helper for POLYDIM onboarding.

Mitigates TOCTOU (verify -> extract on the exact same open file handle via
O_NOFOLLOW/fstat), destructive overwrites (O_CREAT | O_EXCL | O_NOFOLLOW),
Zip-Slip traversal (POSIX '/' and Windows '\\' segments, '..'), drive/UNC
prefixes, Alternate Data Streams (':'), Unicode NFC/NFKC collisions, POSIX
symlinks/special files, encrypted entries, file/dir collisions, and Windows
reparse points / junctions.
"""

from __future__ import annotations

import errno
import hashlib
import hmac
import math
import os
import posixpath
import re
import secrets
import stat
import unicodedata
import zipfile
from pathlib import Path
from typing import BinaryIO, List

_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
_S_IFMT = 0o170000
_S_IFLNK = 0o120000
_S_IFREG = 0o100000
_S_IFDIR = 0o040000
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ALLOWED_COMPRESS_TYPES = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_DRIVE_OR_UNC_RE = re.compile(r"^([A-Za-z]:|\\\\|//)")
_WINDOWS_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


class UnsafeArchiveError(ValueError):
    """Raised when a ZIP archive fails integrity or path-safety checks."""


def _stat_is_reparse_or_symlink(st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return _stat_is_reparse_or_symlink(st)


def _assert_no_reparse_chain(path: Path) -> None:
    abs_path = Path(os.path.abspath(os.fspath(path)))
    for node in reversed([abs_path, *abs_path.parents]):
        if node == node.parent:
            continue
        if _is_reparse_or_symlink(node):
            raise UnsafeArchiveError(f"Path component is a symlink/reparse point: {node}")


def _validate_limits(max_total_bytes: int, max_files: int, max_compression_ratio: float) -> None:
    if isinstance(max_total_bytes, bool) or not isinstance(max_total_bytes, int) or max_total_bytes <= 0:
        raise UnsafeArchiveError("max_total_bytes must be a positive int")
    if isinstance(max_files, bool) or not isinstance(max_files, int) or max_files <= 0:
        raise UnsafeArchiveError("max_files must be a positive int")
    if (
        isinstance(max_compression_ratio, bool)
        or not isinstance(max_compression_ratio, (int, float))
        or not math.isfinite(float(max_compression_ratio))
        or float(max_compression_ratio) <= 0.0
    ):
        raise UnsafeArchiveError("max_compression_ratio must be a finite positive float")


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
    orig_name = info.orig_filename if hasattr(info, "orig_filename") else info.filename
    raw_name = info.filename
    if (
        not orig_name
        or not raw_name
        or "\x00" in orig_name
        or "\x00" in raw_name
        or any(ord(ch) < 0x20 for ch in orig_name)
    ):
        raise UnsafeArchiveError(f"Invalid empty, NUL, or control-char member name: {raw_name!r}")
    if info.flag_bits & 0x1:
        raise UnsafeArchiveError(f"Encrypted ZIP member forbidden: {raw_name!r}")
    if info.compress_type not in _ALLOWED_COMPRESS_TYPES:
        raise UnsafeArchiveError(
            f"Unsupported compression method {info.compress_type} forbidden in ZIP member: {raw_name!r} "
            "(only ZIP_STORED and ZIP_DEFLATED allowed)"
        )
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
        if part.endswith((".", " ")):
            raise UnsafeArchiveError(f"Trailing dot/space forbidden in ZIP member: {raw_name!r}")
        stem = unicodedata.normalize("NFKC", part).split(".", 1)[0].upper()
        if stem in _WINDOWS_RESERVED_STEMS:
            raise UnsafeArchiveError(f"Windows reserved device name forbidden in ZIP member: {raw_name!r}")

    # Check POSIX mode in upper 16 bits of external_attr
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    if unix_mode != 0:
        ftype = unix_mode & _S_IFMT
        if ftype == _S_IFLNK:
            raise UnsafeArchiveError(f"Symlink member forbidden in ZIP: {raw_name!r}")
        if ftype not in (0, _S_IFREG, _S_IFDIR):
            raise UnsafeArchiveError(f"Special file type {oct(ftype)} forbidden: {raw_name!r}")

    # Check Windows NTFS reparse point attribute (bit 0x0400 in lower 16 bits) regardless of create_system
    if info.external_attr & _FILE_ATTRIBUTE_REPARSE_POINT:
        raise UnsafeArchiveError(f"Windows reparse point attribute forbidden: {raw_name!r}")

    # Directory entries must not carry hidden payloads
    if (info.is_dir() or raw_name.endswith(("/", "\\"))) and info.file_size > 0:
        raise UnsafeArchiveError(f"Directory entry with non-zero payload forbidden: {raw_name!r}")

    # Verify normalized POSIX path does not collapse upwards
    joined = posixpath.normpath("/".join(parts))
    if joined.startswith("/") or joined == ".." or joined.startswith("../"):
        raise UnsafeArchiveError(f"Normalized traversal detected: {raw_name!r}")

    return parts


def _ensure_safe_dir(dest_root: Path, rel_parts: List[str], created_dirs: List[Path] | None = None) -> Path:
    cur = dest_root
    for part in rel_parts:
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            cur.mkdir(mode=0o755, exist_ok=False)
            if created_dirs is not None:
                created_dirs.append(cur)
            st = os.lstat(cur)
        if _stat_is_reparse_or_symlink(st):
            raise UnsafeArchiveError(f"Target path component is symlink/reparse point: {cur}")
        if not stat.S_ISDIR(st.st_mode):
            raise UnsafeArchiveError(f"Expected directory, found non-directory: {cur}")
    return cur


def safe_extract_zip(
    zip_path: Path | str,
    dest_dir: Path | str,
    expected_sha256: str | None = None,
    *,
    max_total_bytes: int = 256 * 1024 * 1024,
    max_files: int = 4096,
    max_compression_ratio: float = 100.0,
) -> dict:
    """
    Verify (on the exact open file handle) and safely extract a ZIP archive.

    Returns metadata including verified SHA-256 and extracted file count.
    """
    _validate_limits(max_total_bytes, max_files, max_compression_ratio)
    zpath = Path(zip_path)
    droot = Path(dest_dir)
    _assert_no_reparse_chain(zpath)
    _assert_no_reparse_chain(droot)
    droot.mkdir(parents=True, exist_ok=True)
    if _is_reparse_or_symlink(droot):
        raise UnsafeArchiveError(f"Destination root is a symlink/reparse point: {droot}")
    droot_resolved = droot.resolve(strict=True)

    fd_in = os.open(os.fspath(zpath), os.O_RDONLY | _O_NOFOLLOW | _O_BINARY)
    try:
        st_in = os.fstat(fd_in)
        if _stat_is_reparse_or_symlink(st_in) or not stat.S_ISREG(st_in.st_mode):
            raise UnsafeArchiveError(f"Archive is not a regular non-symlink file: {zpath}")
        if st_in.st_size > max_total_bytes:
            raise UnsafeArchiveError(
                f"Archive physical size {st_in.st_size} exceeds cap {max_total_bytes}"
            )
        fp = os.fdopen(fd_in, "rb")
    except Exception:
        try:
            os.close(fd_in)
        except OSError:
            pass
        raise

    with fp:
        actual_sha256 = compute_stream_sha256(fp)
        if expected_sha256 is not None:
            exp = expected_sha256.strip().lower()
            if not _SHA256_RE.match(exp):
                raise UnsafeArchiveError(f"Invalid expected_sha256 format: {expected_sha256!r}")
            if not hmac.compare_digest(actual_sha256, exp):
                raise UnsafeArchiveError(
                    f"SHA-256 mismatch on {zpath.name}: expected {exp}, got {actual_sha256}"
                )

        extracted_files = 0
        total_written = 0
        with zipfile.ZipFile(fp, "r") as zf:
            infos = zf.infolist()
            if len(infos) > max_files:
                raise UnsafeArchiveError(
                    f"Archive member count {len(infos)} exceeds cap {max_files}"
                )
            # Pre-validate all members before writing anything to disk
            validated = [(info, validate_zip_member(info)) for info in infos]
            seen_paths: set[tuple[str, ...]] = set()
            file_keys: set[tuple[str, ...]] = set()
            dir_keys: set[tuple[str, ...]] = set()
            planned_total = 0
            compressed_total = 0
            for info, parts in validated:
                is_dir_entry = info.is_dir() or info.filename.endswith(("/", "\\"))
                key = tuple(unicodedata.normalize("NFKC", p).casefold() for p in parts)
                if key in seen_paths:
                    raise UnsafeArchiveError(
                        f"Duplicate or case-colliding ZIP member forbidden: {info.filename!r}"
                    )
                seen_paths.add(key)
                if is_dir_entry:
                    dir_keys.add(key)
                else:
                    file_keys.add(key)
                    # Register all parent directories implicitly required by this file
                    for depth in range(1, len(key)):
                        dir_keys.add(key[:depth])
                if info.file_size < 0:
                    raise UnsafeArchiveError(f"Negative member size forbidden: {info.filename!r}")
                if not is_dir_entry:
                    planned_total += info.file_size
                    compressed_total += max(0, info.compress_size)
                    if (
                        info.compress_size > 0
                        and info.file_size > 1024 * 1024
                        and (info.file_size / info.compress_size) > max_compression_ratio
                    ):
                        raise UnsafeArchiveError(
                            f"Zip-bomb compression ratio exceeded for {info.filename!r}"
                        )
            # Reject file vs directory prefix collisions (e.g. 'foo' + 'foo/bar')
            collisions = file_keys & dir_keys
            if collisions:
                raise UnsafeArchiveError(
                    f"File/directory path collision detected in archive: {sorted(collisions)[0]!r}"
                )
            if planned_total > max_total_bytes:
                raise UnsafeArchiveError(
                    f"Archive uncompressed size {planned_total} exceeds cap {max_total_bytes}"
                )
            if (
                compressed_total > 0
                and planned_total > 0
                and (planned_total / compressed_total) > max_compression_ratio
                and (planned_total > 65536 or max_compression_ratio < 100.0)
            ):
                raise UnsafeArchiveError("Archive aggregate compression ratio exceeded (zip bomb)")

            created_files: List[Path] = []
            created_dirs: List[Path] = []
            staged: List[tuple[Path, Path]] = []
            stage_token = f"{os.getpid()}_{secrets.token_hex(8)}"
            try:
                # Phase 1: extract every member to a private staging file (0o600) in its parent directory.
                # Final destination names are never exposed until ALL members pass byte/ratio/CRC checks.
                for idx_member, (info, parts) in enumerate(validated):
                    if info.is_dir() or info.filename.endswith(("/", "\\")):
                        _ensure_safe_dir(droot_resolved, parts, created_dirs)
                        continue

                    parent_dir = _ensure_safe_dir(droot_resolved, parts[:-1], created_dirs)
                    target = parent_dir / parts[-1]
                    target_resolved_parent = parent_dir.resolve(strict=True)
                    try:
                        target_resolved_parent.relative_to(droot_resolved)
                    except ValueError as exc:
                        raise UnsafeArchiveError(f"Path escape detected for {target}") from exc

                    # Fail closed if destination already exists before staging
                    try:
                        os.lstat(target)
                        raise UnsafeArchiveError(
                            f"Refusing to overwrite existing destination file: {target}"
                        )
                    except FileNotFoundError:
                        pass

                    stage_path = parent_dir / f".safezip_{stage_token}_{idx_member}.tmp"
                    stage_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY
                    try:
                        fd_out = os.open(os.fspath(stage_path), stage_flags, 0o600)
                    except FileExistsError as exc:
                        raise UnsafeArchiveError(
                            f"Refusing to reuse existing staging file: {stage_path}"
                        ) from exc
                    staged.append((stage_path, target))
                    member_written = 0
                    with zf.open(info, "r") as src, os.fdopen(fd_out, "wb") as dst:
                        while True:
                            remaining = max_total_bytes - total_written
                            buf = src.read(min(65536, remaining + 1))
                            if not buf:
                                break
                            member_written += len(buf)
                            total_written += len(buf)
                            if total_written > max_total_bytes:
                                raise UnsafeArchiveError("Decompressed byte limit exceeded (zip bomb)")
                            if (
                                info.compress_size > 0
                                and member_written > 65536
                                and (member_written / info.compress_size) > max_compression_ratio
                            ):
                                raise UnsafeArchiveError(
                                    f"Streaming compression ratio exceeded for {info.filename!r}"
                                )
                            if (
                                compressed_total > 0
                                and total_written > 65536
                                and (total_written / compressed_total) > max_compression_ratio
                            ):
                                raise UnsafeArchiveError(
                                    "Streaming aggregate compression ratio exceeded (zip bomb)"
                                )
                            dst.write(buf)
                        dst.flush()
                    extracted_files += 1

                # Phase 2: atomic no-overwrite commit from staged temp files to final paths.
                for stage_path, target in staged:
                    if _is_reparse_or_symlink(target.parent):
                        raise UnsafeArchiveError(f"Target parent became symlink/reparse point: {target.parent}")
                    target.parent.resolve(strict=True).relative_to(droot_resolved)
                    if os.name != "nt":
                        try:
                            os.chmod(stage_path, 0o644)
                        except OSError:
                            pass
                    try:
                        # Atomic no-overwrite publish on POSIX and Windows NTFS.
                        os.link(os.fspath(stage_path), os.fspath(target))
                        os.unlink(os.fspath(stage_path))
                    except FileExistsError as exc:
                        raise UnsafeArchiveError(
                            f"Refusing to overwrite existing destination file: {target}"
                        ) from exc
                    except OSError as exc:
                        if os.name == "nt" and exc.errno in (errno.EPERM, errno.EINVAL, errno.ENOTSUP, errno.EXDEV):
                            try:
                                os.rename(os.fspath(stage_path), os.fspath(target))
                            except FileExistsError as ren_exc:
                                raise UnsafeArchiveError(
                                    f"Refusing to overwrite existing destination file: {target}"
                                ) from ren_exc
                        else:
                            raise
                    created_files.append(target)
            except Exception:
                for sp, _ in staged:
                    try:
                        if sp.exists() and not _is_reparse_or_symlink(sp):
                            sp.unlink(missing_ok=True)
                    except OSError:
                        pass
                for cf in created_files:
                    try:
                        if not _is_reparse_or_symlink(cf):
                            cf.unlink(missing_ok=True)
                    except OSError:
                        pass
                for cd in reversed(created_dirs):
                    try:
                        if not _is_reparse_or_symlink(cd):
                            cd.rmdir()
                    except OSError:
                        pass
                raise

    return {
        "status": "OK",
        "sha256": actual_sha256,
        "extracted_files": extracted_files,
        "total_bytes": total_written,
        "dest_dir": str(droot_resolved),
    }
