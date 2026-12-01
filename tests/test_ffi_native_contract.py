#!/usr/bin/env python3
"""Contrato estricto de FFI nativo (Rust cdylib <-> Python ctypes) sin fallback silencioso."""

import os
import struct
import pytest

from pmtp.pmtp_types import is_native_siphash_loaded, siphash24_u64


def _ref_siphash24_py(key16: bytes, data: bytes) -> int:
    mask = 0xFFFFFFFFFFFFFFFF

    def rotl(x: int, b: int) -> int:
        return ((x << b) | (x >> (64 - b))) & mask

    k0, k1 = struct.unpack("<QQ", key16)
    v0 = 0x736F6D6570736575 ^ k0
    v1 = 0x646F72616E646F6D ^ k1
    v2 = 0x6C7967656E657261 ^ k0
    v3 = 0x7465646279746573 ^ k1

    def sipround() -> None:
        nonlocal v0, v1, v2, v3
        v0 = (v0 + v1) & mask
        v1 = rotl(v1, 13) ^ v0
        v0 = rotl(v0, 32)
        v2 = (v2 + v3) & mask
        v3 = rotl(v3, 16) ^ v2
        v2 = (v2 + v1) & mask
        v1 = rotl(v1, 17) ^ v2
        v2 = rotl(v2, 32)
        v0 = (v0 + v3) & mask
        v3 = rotl(v3, 21) ^ v0

    n = len(data)
    b = (n & 0xFF) << 56
    full_blocks = n // 8
    for i in range(full_blocks):
        m = struct.unpack_from("<Q", data, i * 8)[0]
        v3 ^= m
        for _ in range(2):
            sipround()
        v0 ^= m
    tail = data[full_blocks * 8 :]
    for idx, byte in enumerate(tail):
        b |= byte << (8 * idx)
    v3 ^= b
    for _ in range(2):
        sipround()
    v0 ^= b
    v2 ^= 0xFF
    for _ in range(4):
        sipround()
    return v0 ^ v1 ^ v2 ^ v3


def test_native_ffi_siphash_bit_exact():
    require_ffi = os.environ.get("PMTP_REQUIRE_NATIVE_FFI", "0") == "1"
    loaded = is_native_siphash_loaded()
    if require_ffi:
        assert loaded, "PMTP_REQUIRE_NATIVE_FFI=1 exige biblioteca nativa libatelier_siphash cargada"
    elif not loaded:
        pytest.skip("Biblioteca nativa atelier_siphash no compilada en este host; en CI Linux/macOS/Docker es obligatoria")

    key = b"0123456789abcdef"
    for length in (0, 1, 7, 8, 15, 64, 1024):
        payload = bytes((i * 37) & 0xFF for i in range(length))
        assert siphash24_u64(key, payload) == _ref_siphash24_py(key, payload)
