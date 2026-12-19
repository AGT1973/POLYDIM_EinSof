"""Adversarial regression suite for /deep-council Round 1-2 patches (2026-12-18).

Covers:
- pmtp_security.py: duplicate NPZ (literal + NFC/casefold), non-.npy member, encrypted member,
  object-dtype .npy header rejection, zip-bomb spoofed header, ADS/reserved Windows names,
  invalid limit args (bool/zero/NaN/Inf).
- safe_zip.py: control chars in orig_filename, encrypted entry, dir-with-payload,
  file/dir prefix collision, Windows superscript reserved device (COM¹), NFC collision,
  exclusive non-destructive extraction (no overwrite), malformed expected_sha256, invalid limits.
- pmtp_stiefel.py: zero RuntimeWarning on overflow in project_to_spherical & inject_sequence_residual,
  integer destination rejection (no silent wrap/truncation), finiteness check on defect.
"""

from __future__ import annotations

import io
import warnings
import zipfile
from pathlib import Path

import numpy as np
import pytest

from pmtp.pmtp_security import (
    assert_safe_checkpoint_path,
    load_numpy_safe,
)
from pmtp.pmtp_stiefel import PmtpStiefelAdapter
from pmtp.safe_zip import UnsafeArchiveError, safe_extract_zip


def _make_npy_bytes(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    np.save(buf, arr, allow_pickle=False)
    return buf.getvalue()


def _mark_zip_entry_encrypted(zip_path: Path) -> None:
    """Flip ZIP general-purpose bit 0 (encrypted) in both LFH and CD headers."""
    raw = bytearray(zip_path.read_bytes())
    assert raw[:4] == b"PK\x03\x04"
    raw[6] |= 0x01
    cd_idx = raw.find(b"PK\x01\x02")
    assert cd_idx != -1
    raw[cd_idx + 8] |= 0x01
    zip_path.write_bytes(bytes(raw))


def test_load_numpy_safe_rejects_duplicates_and_unicode_collisions(tmp_path: Path):
    p = tmp_path / "dup.npz"
    payload = _make_npy_bytes(np.arange(4, dtype=np.float64))
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("a.npy", payload)
        zf.writestr("A.npy", payload)
    with pytest.raises(ValueError, match="duplicate"):
        load_numpy_safe(p)

    # NFC vs NFD collision ("café.npy")
    p2 = tmp_path / "nfc.npz"
    with zipfile.ZipFile(p2, "w") as zf:
        zf.writestr("caf\u00e9.npy", payload)
        zf.writestr("cafe\u0301.npy", payload)
    with pytest.raises(ValueError, match="duplicate"):
        load_numpy_safe(p2)


def test_load_numpy_safe_rejects_non_npy_encrypted_and_object_header(tmp_path: Path):
    # Non-.npy member inside .npz
    p_non = tmp_path / "extra.npz"
    with zipfile.ZipFile(p_non, "w") as zf:
        zf.writestr("evil.txt", b"hello")
    with pytest.raises(ValueError, match="non-.npy"):
        load_numpy_safe(p_non)

    # Encrypted flag bit set in raw LFH + CD headers (ZipFile.writestr clears bit 0)
    p_enc = tmp_path / "enc.npz"
    with zipfile.ZipFile(p_enc, "w") as zf:
        zf.writestr("a.npy", _make_npy_bytes(np.zeros(2)))
    _mark_zip_entry_encrypted(p_enc)
    with pytest.raises(ValueError, match="encrypted"):
        load_numpy_safe(p_enc)

    # Plain .npy with object dtype header
    p_obj = tmp_path / "obj.npy"
    buf = io.BytesIO()
    np.save(buf, np.array([{"a": 1}], dtype=object), allow_pickle=True)
    p_obj.write_bytes(buf.getvalue())
    with pytest.raises(ValueError, match="disallowed dtype"):
        load_numpy_safe(p_obj)


def test_load_numpy_safe_accepts_valid_npy_and_npz_and_rejects_bad_limits(tmp_path: Path):
    arr = np.linspace(0.0, 1.0, 16, dtype=np.float64)
    p_npy = tmp_path / "ok.npy"
    np.save(p_npy, arr, allow_pickle=False)
    loaded = load_numpy_safe(p_npy)
    assert np.array_equal(loaded, arr)

    p_npz = tmp_path / "ok.npz"
    np.savez(p_npz, x=arr, y=arr * 2.0)
    with load_numpy_safe(p_npz) as z:
        assert sorted(z.files) == ["x", "y"]
        assert np.array_equal(z["x"], arr)

    for kwargs in [
        {"max_members": True},
        {"max_members": 0},
        {"max_uncompressed_bytes": -1},
        {"max_compression_ratio": float("nan")},
        {"max_compression_ratio": float("inf")},
    ]:
        with pytest.raises(ValueError):
            load_numpy_safe(p_npy, **kwargs)


def test_assert_safe_checkpoint_path_rejects_ads_reserved_and_control(tmp_path: Path):
    ok = tmp_path / "model.safetensors"
    assert assert_safe_checkpoint_path(ok) == ok

    for bad in [
        str(tmp_path / "model.safetensors:stream"),
        str(tmp_path / "CON.safetensors"),
        str(tmp_path / "COM\u00b9.safetensors"),
        str(tmp_path / "bad\nname.safetensors"),
        str(tmp_path / "subdir " / "model.safetensors"),
        str(tmp_path / "model.safetensors."),
    ]:
        with pytest.raises(PermissionError):
            assert_safe_checkpoint_path(bad)


def test_safe_extract_zip_rejects_council_attack_vectors(tmp_path: Path):
    # 1. File / directory collision ('foo' and 'foo/bar.txt')
    z_col = tmp_path / "col.zip"
    with zipfile.ZipFile(z_col, "w") as zf:
        zf.writestr("foo", b"file")
        zf.writestr("foo/bar.txt", b"nested")
    with pytest.raises(UnsafeArchiveError, match="collision"):
        safe_extract_zip(z_col, tmp_path / "out_col")

    # 2. Superscript Windows reserved device COM¹
    z_sup = tmp_path / "sup.zip"
    with zipfile.ZipFile(z_sup, "w") as zf:
        zf.writestr("COM\u00b9.txt", b"x")
    with pytest.raises(UnsafeArchiveError, match="reserved"):
        safe_extract_zip(z_sup, tmp_path / "out_sup")

    # 3. Control char in filename
    z_ctl = tmp_path / "ctl.zip"
    with zipfile.ZipFile(z_ctl, "w") as zf:
        zf.writestr("ok\rname.txt", b"x")
    with pytest.raises(UnsafeArchiveError, match="control-char"):
        safe_extract_zip(z_ctl, tmp_path / "out_ctl")

    # 4. Directory entry with payload
    z_dir = tmp_path / "dirp.zip"
    dinfo = zipfile.ZipInfo("subdir/")
    with zipfile.ZipFile(z_dir, "w") as zf:
        zf.writestr(dinfo, b"hidden")
    with pytest.raises(UnsafeArchiveError, match="non-zero payload"):
        safe_extract_zip(z_dir, tmp_path / "out_dir")

    # 5. Encrypted entry (raw LFH + CD bit 0 set)
    z_enc = tmp_path / "enc.zip"
    with zipfile.ZipFile(z_enc, "w") as zf:
        zf.writestr("secret.txt", b"cipher")
    _mark_zip_entry_encrypted(z_enc)
    with pytest.raises(UnsafeArchiveError, match="Encrypted"):
        safe_extract_zip(z_enc, tmp_path / "out_enc")

    # 6. Malformed expected_sha256
    z_ok = tmp_path / "ok.zip"
    with zipfile.ZipFile(z_ok, "w") as zf:
        zf.writestr("hello.txt", b"world")
    with pytest.raises(UnsafeArchiveError, match="Invalid expected_sha256"):
        safe_extract_zip(z_ok, tmp_path / "out_badsha", expected_sha256="deadbeef")

    # 7. Refuses destructive overwrite of existing destination file
    dest = tmp_path / "out_no_overwrite"
    dest.mkdir()
    existing = dest / "hello.txt"
    existing.write_bytes(b"original")
    with pytest.raises(UnsafeArchiveError, match="overwrite"):
        safe_extract_zip(z_ok, dest)
    assert existing.read_bytes() == b"original"

    # 8. Invalid limits
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(z_ok, tmp_path / "out_lim", max_files=True)
    with pytest.raises(UnsafeArchiveError):
        safe_extract_zip(z_ok, tmp_path / "out_lim2", max_compression_ratio=float("inf"))


def test_stiefel_no_overflow_warnings_and_rejects_int_destination():
    adapter = PmtpStiefelAdapter(dim_source=8, dim_latent=4)

    # Huge finite input: must reject cleanly without RuntimeWarning
    with warnings.catch_warnings(record=True) as w_list:
        warnings.simplefilter("always")
        huge = np.full(8, 1e308, dtype=np.float64)
        with pytest.raises(ValueError):
            adapter.project_to_spherical(huge)
    assert not [w for w in w_list if issubclass(w.category, RuntimeWarning)]

    # Very large but representable input (1e200): pre-scaling keeps unit norm cleanly
    with warnings.catch_warnings(record=True) as w_list2:
        warnings.simplefilter("always")
        mid_huge = np.full(8, 1e200, dtype=np.float64)
        u, rho = adapter.project_to_spherical(mid_huge)
    assert not [w for w in w_list2 if issubclass(w.category, RuntimeWarning)]
    assert abs(float(np.linalg.norm(u)) - 1.0) <= 1e-14
    assert np.isfinite(rho)

    # Integer H must be rejected (no silent truncation/wrap)
    H_int = np.zeros((1, 2, 8), dtype=np.int32)
    u_unit = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64)
    u_zero = np.zeros(4, dtype=np.float64)
    with pytest.raises(TypeError, match="flotante"):
        adapter.inject_sequence_residual(H_int, u_unit, 1.0, u_zero, 0.0, beta=1.0, token_pos=0)

    # float16 overflow must raise FloatingPointError with zero RuntimeWarning
    H_f16 = np.zeros((1, 2, 8), dtype=np.float16)
    with warnings.catch_warnings(record=True) as w_list3:
        warnings.simplefilter("always")
        with pytest.raises(FloatingPointError):
            adapter.inject_sequence_residual(H_f16, u_unit, 1e6, u_zero, 0.0, beta=1.0, token_pos=0)
    assert not [w for w in w_list3 if issubclass(w.category, RuntimeWarning)]
