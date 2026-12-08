# -*- coding: utf-8 -*-
"""
Red Team & Mathematical Verification Suite for Block #9 Modules
===============================================================
Covers:
  1. `polar_retract_order4_np` true Polar factor (right-O(k) equivariance vs QR, zero/rank-collapse rejection)
     and `PmtpEmoSteerStiefel` / `PmtpTpsoGeodesicDispersion` collinear & zero-row fail-closed guards.
  2. `project_stiefel_polar_order4` & `condition_number_stiefel` zero/NaN/singular guards.
  3. `PmtpLatentMoERouter` dimension bounds, zero-activation rejection, and fair dtype bandwidth reduction.
  4. `PmtpMetricsCollector.total_bytes_allocated()` package-import & concurrent snapshot safety.
  5. `symplectic_minkowski`: exact symplecticity at `theta = pi` and `theta = 3*pi` (no `tan(pi/2)` blowup),
     `ValueError` instead of stripped `assert`, and upper-sheet spatial preservation in `minkowski_hyperbolic_retraction`.
  6. `OllamaClusterClient` `file://` SSRF scheme block.
"""

from __future__ import annotations

from contextlib import contextmanager
import math
import numpy as np

try:
    import pytest  # type: ignore
except ImportError:
    class _MiniPytest:
        @staticmethod
        @contextmanager
        def raises(exc_type, match=None):
            import re
            try:
                yield
            except exc_type as exc:
                if match is not None and re.search(match, str(exc)) is None:
                    raise AssertionError(f"Pattern {match!r} not in {exc!r}") from exc
                return
            raise AssertionError(f"Did not raise {exc_type}")

    pytest = _MiniPytest()  # type: ignore

from pmtp.pmtp_sota_operators import (
    PmtpEmoSteerStiefel,
    PmtpTpsoGeodesicDispersion,
    polar_retract_order4_np,
)
from pmtp.pmtp_stiefel_attention import (
    condition_number_stiefel,
    project_stiefel_polar_order4,
)
from pmtp.pmtp_latent_moe import PmtpLatentMoERouter
from pmtp.pmtp_shm_bus import PmtpShmBus
from pmtp.symplectic_minkowski import (
    dual_shear_symplectic_rotation_2d,
    high_dim_torus_symplectic_flow,
    minkowski_hyperbolic_retraction,
    neumaier_minkowski_inner_product,
)
from einsof_mvm_lab.ollama_client import OllamaClusterClient


def test_polar_retract_order4_true_polar_equivariance_and_rank_guard():
    rng = np.random.default_rng(2026)
    X = rng.standard_normal((24, 5))
    U, _, Vt = np.linalg.svd(X, full_matrices=False)
    polar_exact = U @ Vt

    Q_pol = polar_retract_order4_np(X)
    # Must match the unique closest polar factor U V^T (not the column-order-dependent QR factor!)
    assert np.max(np.abs(Q_pol - polar_exact)) <= 1e-14
    assert np.max(np.abs(Q_pol.T @ Q_pol - np.eye(5))) <= 1e-15

    # Right-O(k) equivariance: Polar(X @ R_orth) == Polar(X) @ R_orth
    R_orth, _ = np.linalg.qr(rng.standard_normal((5, 5)))
    assert np.max(np.abs(polar_retract_order4_np(X @ R_orth) - (Q_pol @ R_orth))) <= 1e-13

    # Reject zero, rank-deficient, and NaN matrices
    with pytest.raises(ValueError):
        polar_retract_order4_np(np.zeros((16, 4)))
    with pytest.raises(ValueError):
        polar_retract_order4_np(np.ones((16, 4)))
    bad = X.copy()
    bad[0, 0] = np.nan
    with pytest.raises(ValueError):
        polar_retract_order4_np(bad)

    # EmoSteer rejects zero steer_vec and steer_vec collinear with span(V_base)
    steerer = PmtpEmoSteerStiefel(d_model=16, n_bases=4)
    W0 = polar_retract_order4_np(rng.standard_normal((16, 3)))
    with pytest.raises(ValueError, match="nulo"):
        steerer.steer_matrix(W0, np.zeros(16))
    with pytest.raises(ValueError, match="colineal"):
        steerer.steer_matrix(W0, steerer.V_base[:, 0])

    # TPSO dispersion rejects zero row and preserves unit sphere
    tpso = PmtpTpsoGeodesicDispersion(d_latent=8)
    embs = rng.standard_normal((6, 8))
    res_tpso = tpso.disperse_embeddings(embs, steps=4)
    assert res_tpso["unit_sphere_error"] <= 1e-14
    embs_bad = embs.copy()
    embs_bad[2] = 0.0
    with pytest.raises(ValueError, match="fila nula"):
        tpso.disperse_embeddings(embs_bad)


def test_stiefel_attention_and_latent_moe_and_metrics_guards():
    with pytest.raises(ValueError):
        project_stiefel_polar_order4(np.zeros((16, 4)))
    assert math.isinf(condition_number_stiefel(np.zeros((8, 4))))

    with pytest.raises(ValueError):
        PmtpLatentMoERouter(d_model=64, d_latent=128)
    with pytest.raises(ValueError):
        PmtpLatentMoERouter(d_model=64, d_latent=16, num_experts=4, top_k=8)

    router = PmtpLatentMoERouter(d_model=64, d_latent=16, num_experts=8, top_k=2)
    X_fp32 = np.random.default_rng(7).standard_normal((4, 64)).astype(np.float32)
    routed = router.route_latent(X_fp32)
    # 16 / 64 = 75.0% reduction (must NOT be misreported as 50.0% due to fp32 vs fp64 mixing)
    assert abs(routed["bandwidth_reduction_pct"] - 75.0) <= 1e-12

    X_zero_row = X_fp32.copy()
    X_zero_row[1] = 0.0
    with pytest.raises(ValueError):
        router.route_latent(X_zero_row)

    # PmtpShmBus.metrics.total_bytes_allocated() must NOT raise ModuleNotFoundError on pmtp_types
    bus = PmtpShmBus(prefix="test_m9", max_slabs=2, max_dim=32)
    try:
        bus.publish_tensor(np.ones(16, dtype=np.float64) / 4.0)
        assert bus.metrics.active_leases() == 1
        assert bus.metrics.total_bytes_allocated() == 64 + 2 * 16 * 8
    finally:
        bus.cleanup()


def test_symplectic_pi_singularity_and_minkowski_retraction_and_ollama_scheme():
    # Exact rotation at theta = pi and theta = 3*pi (must map (p, q) -> (-p, -q) with 0 catastrophic error)
    p = np.array([1.25, -3.5], dtype=np.float64)
    q = np.array([-0.75, 2.0], dtype=np.float64)
    for th in (math.pi, -math.pi, 3.0 * math.pi, -101.0 * math.pi):
        p_rot, q_rot = dual_shear_symplectic_rotation_2d(p, q, th)
        assert np.allclose(p_rot, -p, atol=1e-14)
        assert np.allclose(q_rot, -q, atol=1e-14)

    state = np.array([1.0, 2.0, -3.0, 4.0], dtype=np.float64)
    out_pi = high_dim_torus_symplectic_flow(state, np.array([math.pi, 3.0 * math.pi]))
    assert np.allclose(out_pi, -state, atol=1e-14)

    # Minkowski retraction with z0 <= 0 must preserve spatial vector and satisfy <z, z>_L == -|c|
    z_in = np.array([-2.0, 3.0, 4.0], dtype=np.float64)
    z_hyp = minkowski_hyperbolic_retraction(z_in, target_curvature=-2.0)
    assert z_hyp[0] > 0.0
    assert np.allclose(z_hyp[1:], [3.0, 4.0], atol=1e-15)
    assert abs(neumaier_minkowski_inner_product(z_hyp, z_hyp) - (-2.0)) <= 1e-13

    with pytest.raises(ValueError):
        minkowski_hyperbolic_retraction(z_in, target_curvature=0.0)

    # OllamaClusterClient must block non-HTTP schemes (file:// SSRF protection)
    with pytest.raises(ValueError, match="http"):
        OllamaClusterClient(endpoints=["file:///etc/passwd"])
