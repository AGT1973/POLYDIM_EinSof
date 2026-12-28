#!/usr/bin/env python3
"""Regression tests for 2026-12-18 external red-team audit updates."""

from __future__ import annotations
import pytest
pytestmark = pytest.mark.slow

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mthc
from mcp_servers.mathesis_mcp_server import tool_compile_mathesis
from pmtp.pmtp_shm_bus import PmtpShmBus
from pmtp.pmtp_stiefel import PmtpStiefelAdapter as CanonicalStiefelAdapter
from polydim.transport.helena_carrier import HelenaCarrier
from src.pmtp_stiefel import PmtpStiefelAdapter as LegacyShimStiefelAdapter
from tools.header_abi_probe import verify_cross_language_abi


def test_helena_base64_and_dimension_bounds_fail_closed():
    rng = np.random.default_rng(18)
    v = rng.standard_normal(64)
    v /= np.linalg.norm(v)

    for unpack_fn, pack_fn in (
        (HelenaCarrier.unpack_1bit_spinor, HelenaCarrier.pack_1bit_spinor),
        (HelenaCarrier.unpack_4bit, HelenaCarrier.pack_4bit),
        (HelenaCarrier.unpack_4bit_prokv, HelenaCarrier.pack_4bit_prokv),
        (HelenaCarrier.unpack_4bit_scaleshift, HelenaCarrier.pack_4bit_scaleshift),
    ):
        block = pack_fn(v, slab_id="test_bounds")
        meta, vec = HelenaCarrier.parse_carrier_block(block)
        assert vec.shape == (64,)
        assert meta["DIMENSION"] == "64"

        with pytest.raises(ValueError):
            unpack_fn("not-valid-base64!!!", dim=64)
        with pytest.raises(ValueError):
            unpack_fn("AAAA", dim=True)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            unpack_fn("AAAA", dim=0)
        with pytest.raises(ValueError):
            unpack_fn("AAAA", dim=64)


def test_shm_bus_blake2s64_and_strict_release_all():
    bus = PmtpShmBus(prefix="t_1218_b2s", max_slabs=2, max_dim=128, mac_mode="blake2s64")
    try:
        v = np.ones(64, dtype=np.float64) / 8.0
        desc = bus.publish_tensor(v)
        sid = int(desc.split("_")[2])
        arr, _ = bus.read_snapshot_private_verified(sid, verify_mac=True)
        assert np.allclose(arr, v, atol=1e-15)

        with bus.get_zero_copy_dlpack_tensor(sid, verify_mac=True):
            with pytest.raises(RuntimeError, match="lectores activos"):
                bus.release_all(strict=True, wait_ms=0.0)
    finally:
        bus.release_all()


def test_src_pmtp_stiefel_is_canonical_shim():
    assert issubclass(LegacyShimStiefelAdapter, CanonicalStiefelAdapter)
    adapter = LegacyShimStiefelAdapter(16, 4, seed=7)
    u, rho = adapter.project_to_spherical(np.ones(16, dtype=np.float64))
    assert abs(float(np.linalg.norm(u)) - 1.0) <= 1e-14
    assert rho > 0.0
    with pytest.raises(ValueError):
        adapter.project_to_spherical(np.array([np.nan] + [1.0] * 15))


def test_mthc_parser_fail_closed_and_emit_asm():
    bad_src = "UNKNOWN_GARBAGE_TOKEN 123\nRETRACT_STIEFEL SLAB=0x0 | D=8\n"
    tokens = mthc.Lexer(bad_src, "<bad>").tokenize()
    with pytest.raises(SyntaxError, match="Token o sentencia no reconocida"):
        mthc.Parser(tokens, "<bad>").parse_program()

    good_src = "RETRACT_STIEFEL SLAB=0x0 | D=8\nHALT_EQUILIBRIUM SLAB=0x0\n"
    listing = mthc.emit_asm_listing(good_src, target="win64", filename="<good>")
    assert "MATHESIS x86_64 Audit Listing" in listing
    assert "L0000:  RETRACT_STIEFEL" in listing
    assert "L0001:  HALT_EQUILIBRIUM" in listing

    proc = subprocess.run(
        [sys.executable, str(ROOT / "mthc.py"), "-", "--stdin", "--emit-asm"],
        input=good_src,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0
    assert "L0000:  RETRACT_STIEFEL" in proc.stdout


def test_mcp_compile_mathesis_sandbox_and_cleanup():
    src_init = "RETRACT_STIEFEL SLAB=0x0 | D=8 | INIT=1\nHALT_EQUILIBRIUM SLAB=0x0\n"
    res = tool_compile_mathesis({"source_code": src_init, "run": True})
    assert res["status"] == "OK"
    assert res["exit_code"] == 0
    out_bin = res.get("output_binary")
    if out_bin:
        assert not Path(out_bin).exists()
    if sys.platform == "darwin":
        assert res.get("execution_skipped_reason") == "no_macho_emitter_for_darwin"
        return
    assert "execution_exit_code" in res, f"missing execution_exit_code: {res}"
    assert res["execution_exit_code"] == 0, f"unexpected execution result: {res}"
    assert res["sandbox_mode"] in ("win32_minimal_env", "posix_rlimit_isolated")

    # Uninitialized zero slab must fail closed at the SSE2 Stiefel hardware gate
    src_zero = "RETRACT_STIEFEL SLAB=0x0 | D=8\nHALT_EQUILIBRIUM SLAB=0x0\n"
    res_zero = tool_compile_mathesis({"source_code": src_zero, "run": True})
    assert res_zero["status"] == "OK"
    assert res_zero["exit_code"] == 0
    assert res_zero["execution_exit_code"] == 1
    assert "VIOLACION DE INVARIANZA STIEFEL" in res_zero.get("execution_stdout", "")


def test_cross_language_abi_64b_probe():
    report = verify_cross_language_abi(require_native=False)
    assert report["status"] == "PASS"
    assert report["python"]["sizeof"] == 64
