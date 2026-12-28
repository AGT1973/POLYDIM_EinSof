#!/usr/bin/env python3
import math
import pytest
import numpy as np

from pmtp_mlm_orchestrator import attach_stiefel_layer_hook, compute_stiefel_lipschitz_bound
from pmtp.pmtp_riemannian_stiefel import PmtpRiemannianStiefel


def test_compute_stiefel_lipschitz_bound_pure_numpy():
    W_probe = np.eye(8, dtype=np.float64)
    W_probe[0, 0], W_probe[1, 1] = -1.0, -1.0
    alpha_max, spec_diff = compute_stiefel_lipschitz_bound(W_probe, max_rel_drift=0.05)
    assert math.isclose(spec_diff, 2.0, rel_tol=1e-9)
    assert math.isclose(alpha_max, 0.025, rel_tol=1e-9)


@pytest.mark.slow
def test_lipschitz_alpha_bound_enforced():
    torch = pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from benchmarks.fp32_mathesis_ablation_200 import build_tiny_dryrun_model_and_tokenizer
    from benchmarks.real_llm_harness import format_prompt_for_model

    model, tok = build_tiny_dryrun_model_and_tokenizer(seed=20261206)
    d = int(model.config.hidden_size)
    W_probe = np.eye(d, dtype=np.float64)
    W_probe[0, 0], W_probe[1, 1] = -1.0, -1.0
    alpha_max, spec_diff = compute_stiefel_lipschitz_bound(W_probe, max_rel_drift=0.05)
    assert math.isclose(spec_diff, 2.0, rel_tol=1e-9)
    assert math.isclose(alpha_max, 0.025, rel_tol=1e-9)

    enc = tok(format_prompt_for_model(tok, "12 + 5 ="), return_tensors="pt")
    with torch.no_grad():
        h_base = model(**enc, output_hidden_states=True).hidden_states[-1]

    _, handle, diag = attach_stiefel_layer_hook(
        model,
        requested_layer=1,
        alpha=0.50,
        enforce_lipschitz=True,
        max_rel_drift=0.05,
        return_diagnostics=True,
    )
    try:
        assert diag["lipschitz_clamped"] is True
        assert diag["alpha_effective"] <= diag["alpha_lipschitz_max"] + 1e-12
        with torch.no_grad():
            h_hooked = model(**enc, output_hidden_states=True).hidden_states[-1]
        rel_shift = float((h_hooked - h_base).norm() / h_base.norm().clamp_min(1e-12))
        assert rel_shift <= 0.06, f"Residual drift exceeded Lipschitz bound: {rel_shift}"
    finally:
        handle.remove()


@pytest.mark.slow
def test_riemann_lora_cot_fp32_orthogonality():
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    pytest.importorskip("peft")
    from benchmarks.fp32_mathesis_ablation_200 import (
        build_tiny_dryrun_model_and_tokenizer,
        apply_fp32_lora_if_requested,
    )
    from benchmarks.real_llm_harness import format_prompt_for_model, generate_distinct_eval_items

    model, tok = build_tiny_dryrun_model_and_tokenizer(seed=20261206)
    items = generate_distinct_eval_items(n_items=8, seed=20261206)
    pairs = [(format_prompt_for_model(tok, it["prompt"]), it["cot"]) for it in items]

    peft_model, info = apply_fp32_lora_if_requested(
        model, tok, pairs, lora_mode="riemann_cot", train_steps=4, seed=20261206
    )
    assert info["lora_enabled"] is True
    assert info["backend"] == "riemann_lora_cot_fp32"
    assert info["max_stiefel_defect_fp64"] <= 1e-14
    assert len(info["losses"]) == 4
    assert all(math.isfinite(x) for x in info["losses"])

    for name, p in peft_model.named_parameters():
        if p.requires_grad and "lora_A" in name:
            Q = p.detach().cpu().numpy().astype(np.float64).T
            defect_fp32 = PmtpRiemannianStiefel.measure_defect(Q)
            assert defect_fp32 <= 1e-5, f"fp32 cast Stiefel defect too high on {name}: {defect_fp32}"
