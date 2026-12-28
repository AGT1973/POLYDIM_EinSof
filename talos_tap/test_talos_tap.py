"""Deterministic + Red-Team verification suite for TALOS-IR and its 3 edge adapters."""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import numpy as np

# Ensure repository root is importable
_PMTP_ROOT = Path(__file__).resolve().parent.parent
if str(_PMTP_ROOT) not in sys.path:
    sys.path.insert(0, str(_PMTP_ROOT))

from talos_tap import (
    KNOWN_MODEL_SPECS,
    McpCompactAdapter,
    NativeKVAdapter,
    PrefixCacheAPIAdapter,
    build_talos_ir,
    encode_ir_to_helena_png,
    validate_talos_ir,
)


def _assert_raises(fn, label: str) -> None:
    try:
        fn()
    except Exception as exc:
        print(f"PASS_REJECT [{label}]: {type(exc).__name__}: {str(exc)[:80]}")
        return
    raise AssertionError(f"Expected failure for {label} but succeeded")


def _verify_png_crc(png_bytes: bytes) -> None:
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n"), "Bad PNG magic"
    pos = 8
    seen = []
    while pos < len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        tag = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + length]
        crc_file = struct.unpack(">I", png_bytes[pos + 8 + length : pos + 12 + length])[0]
        crc_calc = zlib.crc32(tag + data) & 0xFFFFFFFF
        assert crc_file == crc_calc, f"CRC mismatch in chunk {tag!r}"
        seen.append(tag)
        pos += 12 + length
    assert seen[0] == b"IHDR" and seen[-1] == b"IEND", f"Bad chunk order: {seen}"


def main() -> int:
    rng = np.random.default_rng(20261222)
    raw_a = "Contrato TALOS 2026: monto=1929 USD, entidad=Gosforth Park".encode("utf-8")
    raw_b = "Segundo documento: distancia=40 km".encode("utf-8")
    x_raw = rng.standard_normal((128, 16))

    qwen05 = KNOWN_MODEL_SPECS["qwen2.5-0.5b"]
    smol = KNOWN_MODEL_SPECS["smollm2-360m"]

    # 1. Build canonical IR
    ir_a, mat_a = build_talos_ir(
        raw_a,
        x_raw,
        slab_id="slab_talos_001",
        exact_literals=["1929", "Gosforth Park"],
        mth_source="assert stiefel(X) <= 1e-12",
        source_model_fingerprint=qwen05.fingerprint,
    )
    ir_b, mat_b = build_talos_ir(
        raw_b,
        rng.standard_normal((128, 16)),
        slab_id="slab_talos_002",
        exact_literals=["40 km"],
        source_model_fingerprint=qwen05.fingerprint,
    )
    assert ir_a.stiefel_defect <= 1e-12, f"Defect too high: {ir_a.stiefel_defect}"
    print(f"PASS [TALOS_IR_BUILD]: id={ir_a.ir_id} defect={ir_a.stiefel_defect:.3e} shape={ir_a.shape}")

    # 2. NativeKVAdapter: same-model pass, cross-model fail-closed
    nk = NativeKVAdapter(qwen05, inject_mode="past_key_values")
    env_nk = nk.attach(ir_a, latent_matrix=mat_a)
    assert env_nk.payload["kv_shape_per_layer"] == [1, 2, 16, 64]
    print(f"PASS [NATIVE_KV_SAME_MODEL]: kv_shape={env_nk.payload['kv_shape_per_layer']}")

    nk_cross = NativeKVAdapter(smol, inject_mode="past_key_values")
    _assert_raises(lambda: nk_cross.attach(ir_a, latent_matrix=mat_a), "cross_model_uncalibrated")
    nk_cross_bridged = NativeKVAdapter(smol, has_calibrated_bridge=True)
    env_cb = nk_cross_bridged.attach(ir_a, latent_matrix=mat_a)
    assert "CROSS_MODEL_BRIDGE_ACTIVE" in env_cb.warnings
    print(f"PASS [NATIVE_KV_BRIDGED]: warnings={env_cb.warnings}")

    # 3. PrefixCacheAPIAdapter: Gemini (implicit Interactions API), Claude, OpenAI prefix-invariance + Helena PNG CRC
    prefix = "SYSTEM: TALOS-TAP v1. Mathesis rules frozen."
    for prov in ("gemini", "claude", "openai", "deepseek"):
        ad = PrefixCacheAPIAdapter(
            prov,
            prefix,
            mcp_tools_schema=[{"name": "talos_eval_mth", "description": "Eval .mth"}],
            prompt_cache_key="talos-static-v1" if prov == "openai" else None,
            model_name="gemini-helium" if prov == "gemini" else None,
            previous_interaction_id="int_prev_001" if prov == "gemini" else None,
            thinking_level="high" if prov == "gemini" else None,
        )
        e1 = ad.attach(ir_a, latent_matrix=mat_a, include_helena_png=(prov == "gemini"))
        e2 = ad.attach(ir_b, latent_matrix=mat_b, include_helena_png=False)
        assert e1.static_prefix_sha256 == e2.static_prefix_sha256, f"Prefix drifted for {prov}"
        assert e1.payload["raw_kv_accessible"] is False
        if prov == "gemini":
            assert e1.payload["endpoint"] == "POST /v1beta/interactions"
            assert e1.payload["cache_mode"] == "implicit_prefix"
            assert e1.payload["explicit_cached_contents_supported"] is False
            assert e1.payload["min_implicit_cache_tokens"] == 4096
            assert e1.payload["interaction_scoped_params_resent_per_turn"] is True
            assert e1.payload["previous_interaction_id"] == "int_prev_001"
            assert "CLOSED_API_IMPLICIT_PREFIX_ONLY" in e1.warnings
            assert "OPTION_D_PNG_CARRIER_NOT_INSTRUCTION_CHANNEL" in e1.warnings
    _assert_raises(
        lambda: PrefixCacheAPIAdapter("gemini", prefix, model_name="gemini-helium", cache_mode="explicit"),
        "gemini_helium_explicit_cache_blocked",
    )
    _assert_raises(
        lambda: PrefixCacheAPIAdapter("gemini", prefix, model_name="gemini-4-hydrogen", cache_mode="explicit"),
        "gemini_4_explicit_cache_blocked",
    )
    ad_legacy = PrefixCacheAPIAdapter("gemini", prefix, model_name="gemini-3.8-flash", cache_mode="explicit")
    e_leg = ad_legacy.attach(ir_a, latent_matrix=mat_a)
    assert e_leg.payload["endpoint"] == "POST /v1beta/cachedContents"
    print("PASS [API_PREFIX_CACHE_4_PROVIDERS]: gemini-helium implicit / legacy explicit / claude / openai / deepseek")

    png = encode_ir_to_helena_png(ir_a, mat_a)
    _verify_png_crc(png)
    print(f"PASS [HELENA_PNG_CRC]: bytes={len(png)}")

    # 4. McpCompactAdapter: normal pass + Ghost 1D-leak rejection
    mc = McpCompactAdapter()
    em = mc.attach(ir_a, exit_code=0, mth_check="HALT_EQUILIBRIUM", output_reg=42)
    assert em.payload["slab_id"] == "slab_talos_001"
    print(f"PASS [MCP_COMPACT]: keys={len(em.payload)}")
    _assert_raises(lambda: mc.attach(ir_a, output_reg=[0.1] * 256), "ghost_1d_dump_256")

    # 5. Adversarial Red-Team hounds: NaN, Inf, tampered sideband, non-Stiefel matrix
    bad_nan = x_raw.copy()
    bad_nan[0, 0] = np.nan
    _assert_raises(lambda: build_talos_ir(raw_a, bad_nan, slab_id="s_nan"), "nan_input")

    bad_inf = x_raw.copy()
    bad_inf[3, 2] = np.inf
    _assert_raises(lambda: build_talos_ir(raw_a, bad_inf, slab_id="s_inf"), "inf_input")

    _assert_raises(
        lambda: validate_talos_ir(ir_a, raw_bytes=b"tampered bytes"),
        "tampered_sideband_sha256",
    )
    _assert_raises(
        lambda: build_talos_ir(raw_a, x_raw * 3.0, slab_id="s_nostiefel", retract=False),
        "non_stiefel_unretracted",
    )
    _assert_raises(
        lambda: validate_talos_ir(ir_a, latent_matrix=x_raw),
        "gate2_raw_matrix_mismatch",
    )

    print("ALL_TALOS_TAP_CHECKS_PASSED EXIT_CODE=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
