#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_monthly_sota_20261214.py
Verificación determinista en silicio, espacio de Hilbert y Red-Team adversarial
(Reglas 1, 15 y 19) para las 6 implementaciones SOTA del ciclo mensual 2026-11-14 -> 2026-12-14:
  1. PmtpFragileKVWatermarkShield + PmtpSharedKVCacheBridge
  2. mathesis_concordance_auditor (Concordance 3-capas + Fuzzer diferencial VM vs Win64 vs ELF64)
  3. SafetensorsWeightSpaceOps.consolidate_orthogonal_lora_adapters (COLORS / Joint Null-Space)
  4. PmtpRiemannianStiefel.projected_rk4_stiefel + sketched_mttkrp_neumaier
  5. check_finite_shot_operating_window + pseudo_twirl_non_clifford_rz (Hilbert CPTP)
  6. measure_unembedding_orthogonal_energy + interrogate_unembedding_bottleneck
  + Sabuesos Red-Team (ataque isométrico sigiloso, Lean spoofing/sorry/vacuidad, escalado D=10^6, NaNs/Infs).
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest

import numpy as np
from scipy.linalg import expm

SUITE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SUITE_DIR not in sys.path:
    sys.path.insert(0, SUITE_DIR)

from pmtp import (
    FragileKVWatermarkVerdict,
    PmtpFragileKVWatermarkShield,
    PmtpSharedKVCacheBridge,
    SafetensorsWeightSpaceOps,
    measure_unembedding_orthogonal_energy,
    sketched_mttkrp_neumaier,
)
from pmtp.pmtp_riemannian_stiefel import PmtpRiemannianStiefel
from aladin_quantum_spooler_engine import (
    check_finite_shot_operating_window,
    pseudo_twirl_non_clifford_rz,
)
import mathesis_concordance_auditor as mca
import mthc
from pmtp import pmtp_inspector


class TestMonthlySotaImplementations(unittest.TestCase):
    def test_01_fragile_kv_watermark_and_stealthy_isometry_hound(self):
        rng = np.random.default_rng(20261214)
        secret = b"POLYDIM_SOVEREIGN_KV_SECRET_2027_KEY"
        shield = PmtpFragileKVWatermarkShield(secret_key=secret)
        bridge = PmtpSharedKVCacheBridge(num_layers=2, num_heads=4, head_dim=16, enable_stiefel_keys=True)

        raw_kv = [
            (rng.standard_normal((1, 4, 32, 16)), rng.standard_normal((1, 4, 32, 16))),
            (rng.standard_normal((1, 4, 32, 16)), rng.standard_normal((1, 4, 32, 16))),
        ]
        # Baseline reference without watermark
        base_payload = bridge.export_kv_state(raw_kv)
        sealed_payload = bridge.export_kv_state(raw_kv, watermark_shield=shield)
        self.assertIn("watermark_seals", sealed_payload)

        # Verify sealed keys remain strictly on Stiefel St(16, 128)
        for k_wm, _ in sealed_payload["layers"]:
            kf = np.asarray(k_wm, dtype=np.float64).reshape(-1, 16)
            defect = float(np.max(np.abs(kf.T @ kf - np.eye(16))))
            self.assertLessEqual(defect, 1e-14)
        # And differ from unsealed keys (gauge masked)
        k0_base = np.asarray(base_payload["layers"][0][0], dtype=np.float64)
        k0_wm = np.asarray(sealed_payload["layers"][0][0], dtype=np.float64)
        self.assertGreater(float(np.linalg.norm(k0_wm - k0_base)), 1e-2)

        # Exact roundtrip recovery
        recovered = bridge.import_kv_state(sealed_payload, watermark_shield=shield)
        for idx in range(2):
            k_rec = recovered[idx][0].detach().cpu().numpy() if hasattr(recovered[idx][0], "detach") else np.asarray(recovered[idx][0])
            # Compare in FP32/FP64 depending on torch default dtype
            tol = 1e-6 if k_rec.dtype != np.float64 else 1e-14
            self.assertLessEqual(float(np.max(np.abs(k_rec - np.asarray(base_payload["layers"][idx][0])))), tol)

        # HOUND 1A: Stealthy Isometric Rotation Attack K_atk = U_atk @ K_wm (stays on Stiefel to 1e-16!)
        k_flat = k0_wm.reshape(-1, 16).copy()
        # Swap/rotate first two rows orthogonally (Givens rotation in ambient R^D)
        theta = 0.35
        c, s = math.cos(theta), math.sin(theta)
        r0 = c * k_flat[0, :] - s * k_flat[1, :]
        r1 = s * k_flat[0, :] + c * k_flat[1, :]
        k_flat[0, :], k_flat[1, :] = r0, r1
        # Confirm attacker preserved Stiefel invariance!
        atk_defect = float(np.max(np.abs(k_flat.T @ k_flat - np.eye(16))))
        self.assertLessEqual(atk_defect, 1e-14)
        _, verdict_iso = shield.unseal_and_verify_layer(
            k_flat.reshape(k0_wm.shape),
            sealed_payload["layers"][0][1],
            sealed_payload["watermark_seals"][0],
            expected_layer_idx=0,
        )
        self.assertFalse(verdict_iso.admitted)
        self.assertIn("STEALTHY_ISOMETRY", verdict_iso.reason)

        # HOUND 1B: Value tampering & outlier spike poisoning
        v_tampered = np.asarray(sealed_payload["layers"][0][1], dtype=np.float64).copy()
        v_tampered[0, 0, 0, 0] += 1e-4
        _, verdict_v = shield.unseal_and_verify_layer(
            k0_wm, v_tampered, sealed_payload["watermark_seals"][0], expected_layer_idx=0
        )
        self.assertFalse(verdict_v.admitted)
        self.assertEqual(verdict_v.reason, "ABORT_KV_VALUE_TAMPERED")

        v_spike = np.asarray(sealed_payload["layers"][0][1], dtype=np.float64).copy()
        v_spike[0, 0, 0, :] *= 500.0
        _, verdict_sp = shield.unseal_and_verify_layer(
            k0_wm, v_spike, sealed_payload["watermark_seals"][0], expected_layer_idx=0
        )
        self.assertFalse(verdict_sp.admitted)
        self.assertIn("SPIKE_POISONING", verdict_sp.reason)

    def test_02_mathesis_lean4_concordance_and_differential_ir_fuzzer(self):
        # Run 8 differential trials across MathesisDuckVM, win64 COFF, elf64, and Lean 4 concordance
        fuzz_res = mca.run_joint_ir_differential_fuzz(num_trials=8, seed=20261214)
        self.assertEqual(fuzz_res["trials_passed"], 8)
        self.assertLessEqual(fuzz_res["max_vm_stiefel_defect"], 1e-13)

        # Build a valid reference proof and unleash Hound 2 spoofing attacks
        mth_src = (
            "RETRACT_STIEFEL_MAT | DEST=0x00 | D=64 | K=4\n"
            "LOGIC_ORTHO_NOT | DEST=0x01 | A=0x00 | D=64 | K=4\n"
            "ASSERT_STIEFEL | DEST=0x01 | D=64 | K=4\n"
            "HALT_EQUILIBRIUM | DEST=0x01\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            obj_p = os.path.join(tmpdir, "valid.obj")
            c_res = mthc.compile_mathesis(
                mth_src, obj_p, target="win64", compile_only=True, emit_proof=True, verify_lean=False
            )
            with open(c_res["lean_proof_path"], "r", encoding="utf-8") as f:
                valid_lean = f.read()

        v_ok = mca.audit_lean_concordance(mth_src, valid_lean)
        self.assertTrue(v_ok.admitted, v_ok.reason)

        # HOUND 2A: Hidden `sorry` after nested block comment
        spoof_sorry = valid_lean.replace(
            ":= by decide", ":= /- outer /- nested -/ end -/ by sorry", 1
        )
        v_sorry = mca.audit_lean_concordance(mth_src, spoof_sorry)
        self.assertFalse(v_sorry.admitted)
        self.assertIn("sorry", v_sorry.forbidden_constructs)

        # HOUND 2B: Vacuous empty programOps list `[]`
        spoof_vacuous = valid_lean.split("def programOps : List InstBound :=")[0] + (
            "def programOps : List InstBound := []\n"
            "theorem slabs_within_bss : numSlabs <= maxSlabs := by decide\n"
            "theorem disjoint_distinct_slots (a b : Nat) (h : a < b) : slabEnd a <= slabStart b := by decide\n"
            "theorem all_insts_memory_safe : programOps.all instSafe = true := by decide\n"
            "end Mathesis.PCC\n"
        )
        v_vac = mca.audit_lean_concordance(mth_src, spoof_vacuous)
        self.assertFalse(v_vac.admitted)
        self.assertIn("VACUOUS", v_vac.reason)

        # HOUND 2C: Payload byte spoofing (1 byte off from AST!)
        spoof_bytes = valid_lean.replace("payloadBytes := 2112", "payloadBytes := 1024", 1)
        v_bytes = mca.audit_lean_concordance(mth_src, spoof_bytes)
        self.assertFalse(v_bytes.admitted)
        self.assertIn("BISIMULATION_MISMATCH", v_bytes.reason)

    def test_03_consolidated_orthogonal_lora_subspaces(self):
        rng = np.random.default_rng(77)
        d_out, d_in, r = 128, 96, 8
        # 3 overlapping task adapters (e.g. Mathesis + Quantum + Comms)
        U_shared = rng.standard_normal((d_out, 4))
        adapters = []
        for _ in range(3):
            B_i = np.hstack([U_shared + 0.1 * rng.standard_normal((d_out, 4)), rng.standard_normal((d_out, r - 4))])
            A_i = rng.standard_normal((r, d_in))
            adapters.append((B_i, A_i))

        res = SafetensorsWeightSpaceOps.consolidate_orthogonal_lora_adapters(adapters)
        self.assertEqual(res["total_consolidated_rank"], 3 * r)
        self.assertLessEqual(res["global_stiefel_defect"], 1e-14)
        self.assertLessEqual(res["max_cross_subspace_interference"], 1e-15)
        self.assertEqual(res["merged_delta"].shape, (d_out, d_in))

    def test_04_projected_rk4_stiefel_and_sketched_mttkrp(self):
        rng = np.random.default_rng(1234)
        d, r = 32, 4
        M = rng.standard_normal((d, d))
        Omega = 0.5 * (M - M.T)  # Skew-symmetric generator in so(D)
        X0, _ = np.linalg.qr(rng.standard_normal((d, r)))

        # Exact DAE flow on St(D, r): dX/dt = Omega @ X => X(T) = expm(T * Omega) @ X0
        T = 2.0
        steps_coarse = 40
        steps_fine = 80
        rk_coarse = PmtpRiemannianStiefel.projected_rk4_stiefel(
            X0, lambda t, X: Omega @ X, dt=T / steps_coarse, num_steps=steps_coarse
        )
        rk_fine = PmtpRiemannianStiefel.projected_rk4_stiefel(
            X0, lambda t, X: Omega @ X, dt=T / steps_fine, num_steps=steps_fine
        )
        X_exact = expm(T * Omega) @ X0
        err_coarse = float(np.linalg.norm(rk_coarse["X_final"] - X_exact, ord="fro"))
        err_fine = float(np.linalg.norm(rk_fine["X_final"] - X_exact, ord="fro"))

        # Verify 4th-order convergence (~16x error drop when halving dt) & zero secular Stiefel drift
        self.assertGreater(err_coarse / max(err_fine, 1e-30), 13.5)
        self.assertLessEqual(rk_fine["max_trajectory_stiefel_defect"], 1e-14)

        # Sketched MTTKRP verification against exact X_(1) (C odot B)
        I, J, K, R = 12, 20, 18, 4
        X_ten = rng.standard_normal((I, J, K))
        B = rng.standard_normal((J, R))
        C = rng.standard_normal((K, R))
        exact_mttkrp = np.einsum("ijk,jr,kr->ir", X_ten, B, C)

        sk = sketched_mttkrp_neumaier(X_ten, B, C, sketch_samples=4000, seed=99, retract_stiefel=True)
        rel_err = float(np.linalg.norm(sk["mttkrp_sketch"] - exact_mttkrp, ord="fro")) / float(
            np.linalg.norm(exact_mttkrp, ord="fro")
        )
        self.assertLess(rel_err, 0.08)
        self.assertLessEqual(sk["stiefel_defect"], 1e-14)

    def test_05_qpu_finite_shot_window_and_non_clifford_pseudo_twirling(self):
        # Regla 19.3 typical gamma_dual = 1.1117, bias = 0.05
        win_low = check_finite_shot_operating_window(gamma_dual=1.1117, n_shots=50, unmitigated_bias=0.05)
        win_high = check_finite_shot_operating_window(gamma_dual=1.1117, n_shots=4096, unmitigated_bias=0.05)
        self.assertFalse(win_low["within_operating_window"])
        self.assertTrue(win_high["within_operating_window"])
        self.assertGreater(win_high["mse_reduction_ratio"], 5.0)

        # Hilbert-space non-Clifford T-gate (theta = pi/4) with coherent Z over-rotation delta = 0.12 rad
        psi_plus = np.array([1.0, 1.0], dtype=np.complex128) / math.sqrt(2.0)
        rho_plus = np.outer(psi_plus, psi_plus.conj())
        pt = pseudo_twirl_non_clifford_rz(
            theta_rad=math.pi / 4.0,
            coherent_z_overrotation_rad=0.12,
            rho_in=rho_plus,
            apply_inverse_mitigation=True,
        )
        # 1. CPTP trace preservation & exact equivalence to stochastic Pauli-Z channel
        self.assertLessEqual(pt["trace_preserved_err"], 1e-15)
        self.assertLessEqual(pt["pauli_channel_identity_err"], 1e-15)
        # 2. Quadratic suppression O(delta) -> O(delta^2) BEFORE inversion
        self.assertLess(pt["twirled_frobenius_err"], 0.15 * pt["unmitigated_frobenius_err"])
        # 3. Exact Hilbert recovery AFTER dual/Pauli-Z linear inversion
        self.assertLessEqual(pt["inverted_frobenius_err"], 1e-15)

    def test_06_unembedding_orthogonal_energy_and_redteam_asymptotic_1e6(self):
        rng = np.random.default_rng(31415)
        D, r_vocab = 64, 24
        # Construct rank-deficient/bottlenecked unembedding W_U in R^{40 x 64} of exact rank 24
        Q_full, _ = np.linalg.qr(rng.standard_normal((D, D)))
        Q_dec = Q_full[:, :r_vocab]
        Q_dark = Q_full[:, r_vocab:]
        W_U = rng.standard_normal((40, r_vocab)) @ Q_dec.T

        # Construct latent state with 30% energy in decodable subspace and 70% in orthogonal dark subspace
        H_dec_part = math.sqrt(0.30) * (Q_dec[:, :1].T)
        H_dark_part = math.sqrt(0.70) * (Q_dark[:, :1].T)
        H = H_dec_part + H_dark_part

        rep_suite = measure_unembedding_orthogonal_energy(H, W_U)
        rep_core = pmtp_inspector.interrogate_unembedding_bottleneck(H, W_U)
        self.assertEqual(rep_suite["unembed_effective_rank"], r_vocab)
        self.assertAlmostEqual(rep_suite["orthogonal_dark_energy_ratio"], 0.70, places=12)
        self.assertAlmostEqual(rep_core["orthogonal_dark_energy_ratio"], 0.70, places=12)
        self.assertLessEqual(rep_suite["parseval_relative_error"], 1e-15)
        self.assertLessEqual(rep_suite["orthogonal_1d_logit_leak"], 1e-14)

        # HOUND 3: Asymptotic D = 10^6 Stiefel retraction & NaN/Inf fail-closed guards (Rule 15)
        D_asymp = 1_000_000
        v_asymp = rng.standard_normal((D_asymp, 1))
        v_ret = PmtpRiemannianStiefel._polar_retract_order4_exact(v_asymp)
        defect_1e6 = PmtpRiemannianStiefel.measure_defect(v_ret)
        self.assertLessEqual(defect_1e6, 1e-14)

        bad_nan = np.array([[1.0, float("nan")], [0.0, 1.0]])
        with self.assertRaises(ValueError):
            SafetensorsWeightSpaceOps.consolidate_orthogonal_lora_adapters([bad_nan])
        with self.assertRaises(ValueError):
            PmtpRiemannianStiefel.projected_rk4_stiefel(bad_nan, lambda t, X: X, dt=0.1, num_steps=2)
        with self.assertRaises(ValueError):
            measure_unembedding_orthogonal_energy(bad_nan, np.eye(2))
        with self.assertRaises(ValueError):
            pseudo_twirl_non_clifford_rz(0.5, math.pi / 2.0, np.eye(2) / 2.0, apply_inverse_mitigation=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
