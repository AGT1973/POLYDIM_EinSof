# ============================================================================
# PMTP FAIL-CLOSED SERIALIZATION & WEIGHT LOADING POLICY
# Proyecto: PMTP / POLYDIM-EINSOF
# Requisito SOTA: Prohibición estricta de deserialización pickle (.bin/.pt/.pth)
# ============================================================================

import io
import math
import os
import stat
import unicodedata
import zipfile
from pathlib import Path
from typing import Dict, Any, Optional, Union
import numpy as np
from numpy.lib import format as np_format

SAFE_WEIGHT_EXTENSIONS = (".safetensors",)
BLOCKED_PICKLE_EXTENSIONS = (".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".marshal")
SAFE_NUMPY_EXTENSIONS = (".npy", ".npz")
_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
_S_IFMT = 0o170000
_S_IFREG = 0o100000
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_WINDOWS_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_ALLOWED_NPY_DTYPES_KINDS = frozenset({"b", "i", "u", "f", "c"})
_MAX_NPY_HEADER_BYTES = 1024 * 1024  # 1 MiB cap for NPY header metadata
_MAX_NPY_NDIM = 32


def _stat_is_symlink_or_reparse(st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _is_symlink_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return _stat_is_symlink_or_reparse(st)


def _assert_no_symlink_or_reparse_chain(path: Path) -> None:
    """Verifica con lstat que ni el archivo ni ningún componente padre existente sean symlink/reparse."""
    abs_path = Path(os.path.abspath(os.fspath(path)))
    chain = [abs_path, *abs_path.parents]
    for node in reversed(chain):
        # La raíz del volumen (p.ej. 'E:\\' o '/') no es un symlink de usuario
        if node == node.parent:
            continue
        if _is_symlink_or_reparse(node):
            raise PermissionError(
                f"Fail-closed security policy: symlink/reparse point forbidden in path '{node}'."
            )


def _has_windows_bad_component(raw_str: str) -> Optional[str]:
    """Detecta ADS (':'), dispositivos reservados Windows (con NFKC) y trailing dot/space."""
    if any(ord(ch) < 0x20 for ch in raw_str):
        return "ASCII control character forbidden"
    p = Path(raw_str)
    # Permitir únicamente el ':' de letra de unidad Windows (p.ej. 'E:\\...')
    drive = p.drive
    rest = raw_str[len(drive):] if drive else raw_str
    if ":" in rest:
        return "Colon / Windows ADS forbidden"
    for part in p.parts:
        if part in (drive, "\\", "/", "") or part == drive + "\\":
            continue
        if part.endswith((".", " ")):
            return f"Trailing dot/space forbidden in component {part!r}"
        stem_nfkc = unicodedata.normalize("NFKC", part).split(".", 1)[0].upper()
        if stem_nfkc in _WINDOWS_RESERVED_STEMS:
            return f"Windows reserved device name forbidden: {part!r}"
    return None


def _validate_positive_limits(
    max_uncompressed_bytes: int,
    max_members: int,
    max_compression_ratio: float,
) -> None:
    if isinstance(max_uncompressed_bytes, bool) or not isinstance(max_uncompressed_bytes, int) or max_uncompressed_bytes <= 0:
        raise ValueError("Fail-closed NPZ policy: max_uncompressed_bytes must be a positive int.")
    if isinstance(max_members, bool) or not isinstance(max_members, int) or max_members <= 0:
        raise ValueError("Fail-closed NPZ policy: max_members must be a positive int.")
    if (
        isinstance(max_compression_ratio, bool)
        or not isinstance(max_compression_ratio, (int, float))
        or not math.isfinite(float(max_compression_ratio))
        or float(max_compression_ratio) <= 0.0
    ):
        raise ValueError("Fail-closed NPZ policy: max_compression_ratio must be a finite positive float.")


def _validate_npy_stream_header(
    stream: io.BufferedIOBase,
    payload_limit: int,
    label: str,
) -> int:
    """
    Valida en modo fail-closed el encabezado `.npy` sin ejecutar pickle ni asignar memoria.
    Retorna el tamaño exacto de payload esperado en bytes.
    """
    start = stream.tell()
    magic = stream.read(len(np_format.MAGIC_PREFIX))
    if magic != np_format.MAGIC_PREFIX:
        raise ValueError(f"Fail-closed NPY policy: invalid magic header in '{label}'.")
    stream.seek(start)
    version = np_format.read_magic(stream)
    if version == (1, 0):
        shape, fortran_order, dtype = np_format.read_array_header_1_0(stream)
    elif version == (2, 0):
        shape, fortran_order, dtype = np_format.read_array_header_2_0(stream)
    elif version == (3, 0):
        shape, fortran_order, dtype = np_format._read_array_header(stream, version)
    else:
        raise ValueError(f"Fail-closed NPY policy: unsupported NPY version {version} in '{label}'.")
    del fortran_order

    header_bytes = stream.tell() - start
    if header_bytes > _MAX_NPY_HEADER_BYTES:
        raise ValueError(f"Fail-closed NPY policy: header too large ({header_bytes} B) in '{label}'.")
    if dtype.hasobject or dtype.kind not in _ALLOWED_NPY_DTYPES_KINDS:
        raise ValueError(
            f"Fail-closed NPY policy: disallowed dtype {dtype!r} (kind={dtype.kind!r}) in '{label}'."
        )
    if len(shape) > _MAX_NPY_NDIM:
        raise ValueError(f"Fail-closed NPY policy: rank {len(shape)} exceeds {_MAX_NPY_NDIM} in '{label}'.")
    n_elems = 1
    for dim in shape:
        if not isinstance(dim, int) or dim < 0:
            raise ValueError(f"Fail-closed NPY policy: invalid shape {shape!r} in '{label}'.")
        n_elems *= dim
    expected_data_bytes = n_elems * int(dtype.itemsize)
    if expected_data_bytes > payload_limit:
        raise ValueError(
            f"Fail-closed NPY policy: declared payload {expected_data_bytes} B exceeds budget {payload_limit} B in '{label}'."
        )
    stream.seek(start)
    return expected_data_bytes


def _open_regular_file_readonly(target: Path, max_bytes: int) -> io.BufferedReader:
    """Abre un archivo regular una sola vez (O_NOFOLLOW en POSIX + fstat fail-closed)."""
    _assert_no_symlink_or_reparse_chain(target)
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_BINARY
    fd = os.open(os.fspath(target), flags)
    try:
        st = os.fstat(fd)
        if _stat_is_symlink_or_reparse(st):
            raise PermissionError(
                f"Fail-closed security policy: symlink/reparse point forbidden for '{target.name}'."
            )
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError(
                f"Fail-closed security policy: non-regular file forbidden for '{target.name}'."
            )
        if st.st_size > max_bytes:
            raise ValueError(
                f"Fail-closed NumPy policy: file size {st.st_size} B exceeds cap {max_bytes} B."
            )
        return os.fdopen(fd, "rb")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _validate_npz_member_name(info: zipfile.ZipInfo) -> str:
    raw_name = info.orig_filename if hasattr(info, "orig_filename") else info.filename
    name = info.filename
    if (
        not raw_name
        or not name
        or "\x00" in raw_name
        or "\x00" in name
        or any(ord(ch) < 0x20 for ch in raw_name)
    ):
        raise ValueError(f"Fail-closed NPZ policy: invalid member name {name!r}.")
    if info.flag_bits & 0x1:
        raise ValueError(f"Fail-closed NPZ policy: encrypted member forbidden '{name}'.")
    if name.startswith(("/", "\\")) or ":" in name or name.startswith(("\\\\", "//")):
        raise ValueError(f"Fail-closed NPZ policy: unsafe path prefix/ADS in '{name}'.")
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    if unix_mode != 0 and (unix_mode & _S_IFMT) not in (0, _S_IFREG):
        raise ValueError(f"Fail-closed NPZ policy: non-regular member forbidden '{name}'.")
    if info.external_attr & _FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Fail-closed NPZ policy: reparse-point member forbidden '{name}'.")
    normalized = name.replace("\\", "/")
    parts = normalized.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Fail-closed NPZ policy: invalid path segment in '{name}'.")
    if not parts[-1].lower().endswith(".npy"):
        raise ValueError(f"Fail-closed NPZ policy: non-.npy member forbidden '{name}'.")
    for p in parts:
        if p.endswith((".", " ")):
            raise ValueError(f"Fail-closed NPZ policy: trailing dot/space in '{name}'.")
        stem_nfkc = unicodedata.normalize("NFKC", p).split(".", 1)[0].upper()
        if stem_nfkc in _WINDOWS_RESERVED_STEMS:
            raise ValueError(f"Fail-closed NPZ policy: reserved Windows device name in '{name}'.")
    return unicodedata.normalize("NFC", normalized).casefold()


def assert_safe_checkpoint_path(path: Union[str, os.PathLike]) -> Path:
    """
    Valida en modo fail-closed que un checkpoint local utilice exclusivamente `.safetensors`.
    Rechaza bytes NUL, caracteres de control, ADS, dispositivos Windows, rutas vacías,
    symlinks/reparse points (en toda la cadena) y formatos basados en pickle.
    """
    raw = os.fspath(path)
    if isinstance(raw, bytes):
        raw_str = os.fsdecode(raw)
        has_nul = b"\x00" in raw
    else:
        raw_str = str(raw)
        has_nul = "\x00" in raw_str
    if not raw_str or has_nul or "\x00" in raw_str:
        raise PermissionError(
            "Fail-closed security policy: empty path or embedded NUL byte forbidden."
        )
    bad = _has_windows_bad_component(raw_str)
    if bad is not None:
        raise PermissionError(f"Fail-closed security policy: {bad} in '{raw_str}'.")
    resolved = Path(raw_str)
    _assert_no_symlink_or_reparse_chain(resolved)
    suffix = resolved.suffix.lower()
    if suffix in BLOCKED_PICKLE_EXTENSIONS:
        raise PermissionError(
            f"Fail-closed security policy: blocked pickle-backed artifact '{resolved.name}'. "
            "Use '.safetensors' only."
        )
    if suffix not in SAFE_WEIGHT_EXTENSIONS:
        raise PermissionError(
            f"Fail-closed security policy: unsupported checkpoint extension '{suffix or '<none>'}' "
            f"for '{resolved.name}'. Allowed: {SAFE_WEIGHT_EXTENSIONS}."
        )
    return resolved


def build_safe_hf_load_kwargs(extra_kwargs: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Construye argumentos fail-closed para `AutoModel*.from_pretrained(...)`,
    forzando `use_safetensors=True` y `trust_remote_code=False`.
    """
    cfg: Dict[str, Any] = dict(extra_kwargs or {})
    if cfg.get("use_safetensors") is False:
        raise PermissionError("Fail-closed policy violation: 'use_safetensors=False' is forbidden.")
    if cfg.get("trust_remote_code") is True:
        raise PermissionError("Fail-closed policy violation: 'trust_remote_code=True' is forbidden by default.")
    cfg["use_safetensors"] = True
    cfg["trust_remote_code"] = False
    return cfg


def load_numpy_safe(
    path: Union[str, os.PathLike],
    *,
    max_uncompressed_bytes: int = 1024 * 1024 * 1024,
    max_members: int = 4096,
    max_compression_ratio: float = 100.0,
) -> Any:
    """
    Carga arreglos NumPy con `allow_pickle=False` estricto (inmune a object-array RCE),
    usando un único descriptor de archivo (`O_NOFOLLOW` + `fstat`, anti-TOCTOU),
    validando cadena de symlinks/reparse, extensión `.npy`/`.npz`, encabezados `.npy`,
    entradas duplicadas (NFC + casefold) y cotas reales anti-zip-bomb en streaming.
    """
    _validate_positive_limits(max_uncompressed_bytes, max_members, max_compression_ratio)
    raw = os.fspath(path)
    raw_str = os.fsdecode(raw) if isinstance(raw, bytes) else str(raw)
    if not raw_str or "\x00" in raw_str:
        raise PermissionError("Fail-closed security policy: empty path or NUL byte forbidden.")
    bad = _has_windows_bad_component(raw_str)
    if bad is not None:
        raise PermissionError(f"Fail-closed security policy: {bad} in '{raw_str}'.")
    target = Path(raw_str)
    suffix = target.suffix.lower()
    if suffix not in SAFE_NUMPY_EXTENSIONS:
        raise PermissionError(
            f"Fail-closed security policy: unsupported NumPy extension '{suffix or '<none>'}'. "
            f"Allowed: {SAFE_NUMPY_EXTENSIONS}."
        )

    # Abrir una sola vez (elimina TOCTOU entre lstat / is_zipfile / ZipFile / np.load)
    with _open_regular_file_readonly(target, max_uncompressed_bytes) as fh:
        is_zip = zipfile.is_zipfile(fh)
        fh.seek(0)
        if suffix == ".npz" or is_zip:
            if not is_zip:
                raise ValueError(f"Fail-closed NPZ policy: '{target.name}' is not a valid ZIP/NPZ archive.")
            out_buf = io.BytesIO()
            with zipfile.ZipFile(fh, "r") as zf:
                infos = zf.infolist()
                if len(infos) > max_members:
                    raise ValueError(
                        f"Fail-closed NPZ policy: member count {len(infos)} exceeds cap {max_members}."
                    )
                seen: set[str] = set()
                total_uncompressed = 0
                total_compressed = 0
                for info in infos:
                    norm = _validate_npz_member_name(info)
                    if norm in seen:
                        raise ValueError(
                            f"Fail-closed NPZ policy: duplicate archive entry '{info.filename}'."
                        )
                    seen.add(norm)
                    if info.file_size < 0:
                        raise ValueError(
                            f"Fail-closed NPZ policy: negative member size for '{info.filename}'."
                        )
                    total_uncompressed += info.file_size
                    total_compressed += max(0, info.compress_size)
                    if total_uncompressed > max_uncompressed_bytes:
                        raise ValueError(
                            f"Fail-closed NPZ policy: uncompressed size {total_uncompressed} exceeds cap {max_uncompressed_bytes}."
                        )
                    if (
                        info.compress_size > 0
                        and (info.file_size / info.compress_size) > max_compression_ratio
                        and info.file_size > 1024 * 1024
                    ):
                        raise ValueError(
                            f"Fail-closed NPZ policy: suspicious compression ratio on '{info.filename}'."
                        )
                if (
                    total_compressed > 0
                    and (total_uncompressed / total_compressed) > max_compression_ratio
                    and total_uncompressed > 1024 * 1024
                ):
                    raise ValueError("Fail-closed NPZ policy: aggregate compression ratio exceeds cap.")

                # Re-empaquetar en BytesIO acotado validando bytes reales + header .npy (inmune a header spoofing)
                actual_total = 0
                with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_STORED) as clean_zf:
                    for info in infos:
                        member_buf = io.BytesIO()
                        member_bytes = 0
                        remaining = max_uncompressed_bytes - actual_total
                        with zf.open(info, "r") as src:
                            while True:
                                chunk = src.read(min(65536, remaining + 1))
                                if not chunk:
                                    break
                                member_bytes += len(chunk)
                                actual_total += len(chunk)
                                remaining -= len(chunk)
                                if actual_total > max_uncompressed_bytes:
                                    raise ValueError(
                                        "Fail-closed NPZ policy: decompressed stream exceeded byte cap (zip bomb)."
                                    )
                                if (
                                    info.compress_size > 0
                                    and member_bytes > 1024 * 1024
                                    and (member_bytes / info.compress_size) > max_compression_ratio
                                ):
                                    raise ValueError(
                                        f"Fail-closed NPZ policy: streaming compression ratio exceeded on '{info.filename}'."
                                    )
                                member_buf.write(chunk)
                        member_buf.seek(0)
                        _validate_npy_stream_header(
                            member_buf,
                            payload_limit=max_uncompressed_bytes,
                            label=info.filename,
                        )
                        clean_zf.writestr(info.filename, member_buf.getvalue())
            out_buf.seek(0)
            return np.load(out_buf, allow_pickle=False)

        # Plain `.npy`: validar encabezado antes de reservar memoria en NumPy
        _validate_npy_stream_header(fh, payload_limit=max_uncompressed_bytes, label=target.name)
        return np.load(fh, allow_pickle=False)
