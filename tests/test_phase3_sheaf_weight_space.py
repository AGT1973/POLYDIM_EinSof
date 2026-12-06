#!/usr/bin/env python3
"""
test_phase3_sheaf_weight_space.py — Verificación Popperiana y Red Team
de Deep Council Fase 3 (Área 5):
  1. Enrutamiento Sheaf Celular, Hodge 1-Laplacian y Cohomología de Submersión
  2. Weight-Space Programming directo sobre .safetensors (cero pickle)
"""

import numpy as np
import pytest

from pmtp import (
    CellularSheafRouter,
    SafetensorsWeightSpaceOps,
)


def _ortho(d: int, k: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.standard_normal((d, k)), mode="reduced")
    return q.astype(np.float64)


# ============================================================================
# 1. Sheaf Celular, Hodge 1-Laplacian & Submersión St(k,D) -> Gr(k,D)
# ============================================================================

def test_sheaf_flat_consensus_vs_twisted_obstruction():
    # Ciclo de 4 nodos con dimensión 3 y mapas ortogonales consistentes (holonomía = I)
    R01 = _ortho(3, 3, seed=1)
    R12 = _ortho(3, 3, seed=2)
    R23 = _ortho(3, 3, seed=3)
    R30 = (R01.T @ R12.T @ R23.T)  # R30 @ R23 @ R12 @ R01 == I

    flat = CellularSheafRouter(num_nodes=4, node_dim=3)
    flat.add_edge(0, 1, F_u=R01, F_v=np.eye(3))
    flat.add_edge(1, 2, F_u=R12, F_v=np.eye(3))
    flat.add_edge(2, 3, F_u=R23, F_v=np.eye(3))
    flat.add_edge(3, 0, F_u=R30, F_v=np.eye(3))

    rng = np.random.default_rng(10)
    x0 = rng.standard_normal((4, 3))
    res_flat = flat.diffuse_0_cochain(x0, steps=250, obstruction_tol=1e-6)
    assert res_flat.topological_obstruction is False
    assert res_flat.final_frustration < 1e-6 * max(res_flat.initial_frustration, 1.0)

    # Haz torcido (holonomía = -I): obstrucción cohomológica H^1 != 0 impide frustración cero
    twisted = CellularSheafRouter(num_nodes=4, node_dim=3)
    twisted.add_edge(0, 1, F_u=R01, F_v=np.eye(3))
    twisted.add_edge(1, 2, F_u=R12, F_v=np.eye(3))
    twisted.add_edge(2, 3, F_u=R23, F_v=np.eye(3))
    twisted.add_edge(3, 0, F_u=-R30, F_v=np.eye(3))

    res_tw = twisted.diffuse_0_cochain(x0, steps=250, obstruction_tol=1e-3)
    assert res_tw.topological_obstruction is True
    # Con anclaje (anchor_alpha=0.2) la frustración irreducible permanece > 0
    res_tw_anc = twisted.diffuse_0_cochain(x0, steps=250, obstruction_tol=1e-3, anchor_alpha=0.2)
    assert res_tw_anc.topological_obstruction is True
    assert res_tw_anc.final_frustration > 1e-2


def test_hodge_1_laplacian_hollow_vs_filled_triangle():
    # 1) Ciclo hueco (0->1, 1->2, 0->2 sin triángulo): betti_1 = dim = 2
    hollow = CellularSheafRouter(num_nodes=3, node_dim=2)
    e01 = hollow.add_edge(0, 1)
    e12 = hollow.add_edge(1, 2)
    e02 = hollow.add_edge(0, 2)

    rng = np.random.default_rng(22)
    flow = rng.standard_normal(3 * 2)
    h_hollow = hollow.hodge_decompose_1_cochain(flow)
    assert h_hollow.orthogonality_error <= 1e-13
    assert h_hollow.harmonic_l1_residual <= 1e-13
    assert h_hollow.betti_1_est == 2
    assert h_hollow.harmonic_energy_ratio > 0.01

    # 2) Llenar con 2-símplice (triángulo coherente -> delta_1 @ delta_0 == 0, betti_1 == 0)
    hollow.add_triangle(e01, e12, e02)
    assert hollow.cochain_complex_defect() <= 1e-14

    h_filled = hollow.hodge_decompose_1_cochain(flow)
    assert h_filled.orthogonality_error <= 1e-13
    assert h_filled.betti_1_est == 0
    assert h_filled.harmonic_energy_ratio <= 1e-14
    rebuilt = h_filled.gradient_flow + h_filled.curl_flow + h_filled.harmonic_flow
    assert np.allclose(rebuilt, flow, atol=1e-12)


def test_submersion_horizontal_vertical_split_and_fail_closed():
    U = _ortho(16, 4, seed=33)
    rng = np.random.default_rng(44)
    raw = rng.standard_normal((16, 4))
    split = CellularSheafRouter.verify_submersion_cohomology(U, raw)
    assert split.orthogonality_error <= 1e-14
    assert split.reconstruction_error <= 1e-14
    assert np.max(np.abs(U.T @ split.horizontal)) <= 1e-14

    # Rechazar mapas de restricción no isométricos o entradas NaN
    sheaf = CellularSheafRouter(num_nodes=2, node_dim=3)
    with pytest.raises(ValueError, match="Stiefel"):
        sheaf.add_edge(0, 1, F_u=np.eye(3) * 1.5)
    sheaf.add_edge(0, 1)
    with pytest.raises(ValueError, match="finito"):
        sheaf.diffuse_0_cochain(np.array([np.nan, 0.0, 0.0, 1.0, 0.0, 0.0]))


# ============================================================================
# 2. Weight-Space Programming Directo sobre .safetensors
# ============================================================================

def test_weight_space_blocks_pickle_and_nan(tmp_path):
    st_np = pytest.importorskip("safetensors.numpy")
    bad_pt = tmp_path / "evil.pt"
    bad_pt.write_bytes(b"fake_pickle")
    with pytest.raises(PermissionError, match="safetensors"):
        SafetensorsWeightSpaceOps.inspect_weight_space(bad_pt)

    nan_st = tmp_path / "nan.safetensors"
    arr = np.eye(8, 4, dtype=np.float64)
    arr[0, 0] = np.nan
    st_np.save_file({"w": arr}, str(nan_st))
    with pytest.raises(ValueError, match="NaN"):
        SafetensorsWeightSpaceOps.inspect_weight_space(nan_st)

    empty_st = tmp_path / "empty.safetensors"
    st_np.save_file({"w": np.empty((0, 4), dtype=np.float64)}, str(empty_st))
    with pytest.raises(ValueError, match="vacío"):
        SafetensorsWeightSpaceOps.inspect_weight_space(empty_st)


def test_weight_space_project_geodesic_blend_task_vec_and_steer(tmp_path):
    st_np = pytest.importorskip("safetensors.numpy")
    rng = np.random.default_rng(88)
    p_base = tmp_path / "base.safetensors"
    p_a = tmp_path / "model_a.safetensors"
    p_b = tmp_path / "model_b.safetensors"
    p_proj = tmp_path / "proj.safetensors"
    p_blend = tmp_path / "blend.safetensors"
    p_task = tmp_path / "task.safetensors"
    p_steer = tmp_path / "steer.safetensors"

    W_raw = rng.standard_normal((32, 6))
    bias = np.array([1.0, -2.0, 3.0], dtype=np.float64)
    st_np.save_file({"attn.q": W_raw, "bias": bias}, str(p_base))

    # Proyección directa a St(6, 32)
    proj_res = SafetensorsWeightSpaceOps.project_stiefel_weights(p_base, p_proj)
    assert proj_res["max_defect"] <= 1e-15

    report = SafetensorsWeightSpaceOps.inspect_weight_space(p_proj)
    assert report.max_stiefel_defect <= 1e-15
    assert report.num_tensors == 2

    # Gauge O(k) extremo: model_b = -model_a (sin Procrustes 0.5*A + 0.5*B == 0 -> colapso!)
    W_a = _ortho(32, 6, seed=90)
    st_np.save_file({"attn.q": W_a, "bias": bias}, str(p_a))
    st_np.save_file({"attn.q": -W_a, "bias": bias + 2.0}, str(p_b))

    blend_res = SafetensorsWeightSpaceOps.geodesic_stiefel_blend(
        p_a, p_b, p_blend, t=0.5, stiefel_keys=["attn.q"], align_procrustes=True
    )
    assert blend_res["max_defect"] <= 1e-15
    blended = SafetensorsWeightSpaceOps.load_safe_dict(p_blend)
    assert np.allclose(blended["attn.q"], W_a, atol=1e-14)
    assert np.allclose(blended["bias"], bias + 1.0, atol=1e-14)

    # Task vector arithmetic con re-proyección Stiefel
    task_res = SafetensorsWeightSpaceOps.task_vector_arithmetic(
        p_proj, [p_a, p_b], [0.25, -0.15], p_task, retract_keys=["attn.q"]
    )
    assert task_res["max_defect"] <= 1e-15

    # Null-space steering directo sobre .safetensors
    V_base = _ortho(32, 4, seed=91)
    steer_vec = rng.standard_normal(32)
    steer_res = SafetensorsWeightSpaceOps.apply_nullspace_steer(
        p_proj, p_steer, key="attn.q", steer_vec=steer_vec, v_base=V_base, alpha=0.15
    )
    assert steer_res["stiefel_defect"] <= 1e-15
    assert steer_res["base_subspace_leak"] <= 1e-14
