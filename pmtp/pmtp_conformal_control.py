# ============================================================================
# PMTP WEIGHTED CONFORMAL CONTROL X WITH DETERMINISTIC STIEFEL FALLBACK
# Proyecto: PMTP (Polydim Memory Tensor Protocol) — Deep Council Fase 2 (Area 4)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# Base Teórica: Adaptive Conformal Calibration under Drift (Zenodo 24801155),
#               Barber et al. Non-Exchangeable Conformal Prediction,
#               PmtpAdmissibilityGate (St(k, D) / Gr(k, D))
# ============================================================================
"""
Control X estadístico-geométrico basado en predicción conformal ponderada bajo
deriva (exponential decay weights rho in (0, 1]) acoplado con caída
determinista obligatoria al Gate duro de Stiefel (`PmtpAdmissibilityGate`).

Invariantes de Seguridad (Ciclo 4 / Arbitraje Ejecutivo):
1. Ningún cuantil estadístico puede admitir un tensor que viole Gate 1
   (finitud/compilabilidad) o Gate 2 (defecto Stiefel > hard_stiefel_tol).
2. Si la ventana de calibración es insuficiente, si el cuantil ponderado es
   +inf, o si se detecta violación de intercambiabilidad / deriva severa,
   Control X activa `deterministic_fallback=True` y delega estrictamente al
   Gate determinista duro.
"""

from collections import deque
from dataclasses import dataclass
import math
from typing import Deque, Optional, Sequence, Tuple
import numpy as np

from .pmtp_admissibility import AdmissibilityVerdict, PmtpAdmissibilityGate


@dataclass(frozen=True)
class ConformalControlVerdict:
    admitted: bool
    nonconformity_score: float
    weighted_quantile: float
    effective_sample_size: float
    drift_ratio: float
    deterministic_fallback: bool
    hard_gate_verdict: AdmissibilityVerdict
    reason: str


class WeightedConformalControlX:
    """
    Control X Conformal Ponderado con Fallback Determinista a St(k, D).
    """

    def __init__(
        self,
        alpha: float = 0.05,
        decay_rho: float = 0.95,
        window_size: int = 256,
        min_calib_samples: int = 10,
        drift_ratio_threshold: float = 3.0,
        min_effective_n: float = 8.0,
        hard_score_ceiling: float = 1e-4,
        gate: Optional[PmtpAdmissibilityGate] = None,
    ) -> None:
        if not (0.0 < alpha < 1.0):
            raise ValueError(f"alpha debe estar en (0, 1), recibido {alpha}")
        if not (0.0 < decay_rho <= 1.0):
            raise ValueError(f"decay_rho debe estar en (0, 1], recibido {decay_rho}")
        if window_size < 1 or min_calib_samples < 1:
            raise ValueError("window_size y min_calib_samples deben ser >= 1")
        if drift_ratio_threshold <= 1.0:
            raise ValueError("drift_ratio_threshold debe ser > 1.0")

        self.alpha = float(alpha)
        self.decay_rho = float(decay_rho)
        self.window_size = int(window_size)
        self.min_calib_samples = int(min_calib_samples)
        self.drift_ratio_threshold = float(drift_ratio_threshold)
        self.min_effective_n = float(min_effective_n)
        self.hard_score_ceiling = float(hard_score_ceiling)
        self.gate = gate if gate is not None else PmtpAdmissibilityGate()
        self._scores: Deque[float] = deque(maxlen=self.window_size)

    @property
    def calibration_count(self) -> int:
        return len(self._scores)

    def clear_calibration(self) -> None:
        self._scores.clear()

    @staticmethod
    def score_from_verdict(verdict: AdmissibilityVerdict) -> float:
        """
        Convierte un veredicto de admisibilidad en nonconformity score no negativo:
        combina defecto Stiefel, distancia geodésica en Gr(k,D) y desalineación de base.
        """
        if not (verdict.gate1_compilable and verdict.gate2_stiefel_valid):
            return float("inf")
        if verdict.mode == "grassmann_quotient":
            return float(max(0.0, verdict.stiefel_defect + verdict.grassmann_distance))
        cos_gap = max(0.0, 1.0 - float(verdict.basis_cosine))
        return float(max(0.0, verdict.stiefel_defect + verdict.grassmann_distance + cos_gap))

    def observe_score(self, score: float) -> None:
        """Registra un score finito no negativo en la ventana de calibración."""
        val = float(score)
        if not math.isfinite(val) or val < 0.0:
            raise ValueError(f"Nonconformity score inválido para calibración: {score}")
        self._scores.append(val)

    def calibrate_batch(self, scores: Sequence[float]) -> int:
        """Ingesta por lotes de scores finitos de calibración."""
        added = 0
        for s in scores:
            self.observe_score(float(s))
            added += 1
        return added

    def _compute_weights_and_stats(self) -> Tuple[np.ndarray, float, float]:
        n = len(self._scores)
        if n == 0:
            return np.empty(0, dtype=np.float64), 0.0, 1.0
        # Pesos exponenciales: el más reciente (índice n-1) recibe rho^0 = 1.0
        exponents = np.arange(n - 1, -1, -1, dtype=np.float64)
        raw_w = np.power(self.decay_rho, exponents)
        w_sum = float(np.sum(raw_w))
        w_sq_sum = float(np.sum(raw_w * raw_w))
        n_eff = (w_sum * w_sum) / w_sq_sum if w_sq_sum > 0.0 else 0.0

        # Detector de deriva entre primera mitad histórica y tercio reciente
        arr = np.asarray(self._scores, dtype=np.float64)
        drift_ratio = 1.0
        if n >= max(6, self.min_calib_samples):
            split = max(3, n // 2)
            recent_len = max(2, n // 3)
            hist_med = float(np.median(arr[:split]))
            recent_med = float(np.median(arr[-recent_len:]))
            denom = max(hist_med, 1e-12)
            drift_ratio = recent_med / denom
        return raw_w, n_eff, drift_ratio

    def weighted_quantile(self) -> Tuple[float, float, float]:
        """
        Calcula el cuantil conformal ponderado (1 - alpha) con masa +inf en el punto de prueba.
        Retorna (q_hat, effective_sample_size, drift_ratio).
        """
        n = len(self._scores)
        if n == 0:
            return float("inf"), 0.0, 1.0

        raw_w, n_eff, drift_ratio = self._compute_weights_and_stats()
        total_w = float(np.sum(raw_w)) + 1.0  # +1.0 para w_{n+1} = 1 en +inf
        norm_w = raw_w / total_w

        scores_arr = np.asarray(self._scores, dtype=np.float64)
        order = np.argsort(scores_arr, kind="mergesort")
        sorted_scores = scores_arr[order]
        sorted_w = norm_w[order]

        cum_w = np.cumsum(sorted_w)
        target = 1.0 - self.alpha
        idx = int(np.searchsorted(cum_w, target, side="left"))
        if idx >= len(sorted_scores):
            return float("inf"), n_eff, drift_ratio
        return float(sorted_scores[idx]), n_eff, drift_ratio

    def evaluate(
        self,
        X: np.ndarray,
        reference: Optional[np.ndarray] = None,
        mode: str = "grassmann_quotient",
        mth_compilable: bool = True,
        update_on_admit: bool = False,
        exchangeability_violated: bool = False,
    ) -> ConformalControlVerdict:
        """
        Evalúa Control X Conformal Ponderado sobre X in R^{D x k}.
        Aplica primero Gate 1/2/3 duros; luego valida cobertura conformal ponderada
        con fallback determinista automático bajo deriva o déficit de muestra.
        """
        hard_verdict = self.gate.evaluate(
            X,
            reference=reference,
            mode=mode,
            mth_compilable=mth_compilable,
        )
        score = self.score_from_verdict(hard_verdict)

        # Invariante duro: Gate 1 o Gate 2 rotos JAMÁS pueden ser admitidos por estadística
        if not (hard_verdict.gate1_compilable and hard_verdict.gate2_stiefel_valid):
            return ConformalControlVerdict(
                admitted=False,
                nonconformity_score=score,
                weighted_quantile=float("inf"),
                effective_sample_size=0.0,
                drift_ratio=1.0,
                deterministic_fallback=True,
                hard_gate_verdict=hard_verdict,
                reason=f"CTRL_X_HARD_GATE_REJECT:{hard_verdict.reason}",
            )

        q_hat, n_eff, drift_ratio = self.weighted_quantile()
        insufficient_calib = self.calibration_count < self.min_calib_samples or n_eff < self.min_effective_n
        drift_triggered = exchangeability_violated or (drift_ratio > self.drift_ratio_threshold)
        quantile_unbounded = not math.isfinite(q_hat)

        if insufficient_calib or drift_triggered or quantile_unbounded:
            # Caída determinista obligatoria al Gate duro de Stiefel/Grassmann
            admitted = bool(hard_verdict.admitted)
            if drift_triggered:
                why = f"CTRL_X_FALLBACK_DRIFT(ratio={drift_ratio:.2f}):{hard_verdict.reason}"
            elif insufficient_calib:
                why = f"CTRL_X_FALLBACK_CALIB(n={self.calibration_count},neff={n_eff:.1f}):{hard_verdict.reason}"
            else:
                why = f"CTRL_X_FALLBACK_Q_INF:{hard_verdict.reason}"
            return ConformalControlVerdict(
                admitted=admitted,
                nonconformity_score=score,
                weighted_quantile=q_hat,
                effective_sample_size=n_eff,
                drift_ratio=drift_ratio,
                deterministic_fallback=True,
                hard_gate_verdict=hard_verdict,
                reason=why,
            )

        # Conformal admitido solo si también pasa el Gate duro y el techo absoluto
        eff_threshold = min(q_hat, self.hard_score_ceiling)
        admitted = bool(hard_verdict.admitted and (score <= eff_threshold))
        if admitted and update_on_admit:
            self.observe_score(score)

        reason = (
            f"CTRL_X_CONFORMAL_ADMITTED(s={score:.3e}<=q={q_hat:.3e})"
            if admitted
            else f"CTRL_X_CONFORMAL_REJECTED(s={score:.3e},thr={eff_threshold:.3e},hard={hard_verdict.reason})"
        )
        return ConformalControlVerdict(
            admitted=admitted,
            nonconformity_score=score,
            weighted_quantile=q_hat,
            effective_sample_size=n_eff,
            drift_ratio=drift_ratio,
            deterministic_fallback=False,
            hard_gate_verdict=hard_verdict,
            reason=reason,
        )
