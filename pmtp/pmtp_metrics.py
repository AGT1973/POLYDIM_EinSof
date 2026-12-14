# ============================================================================
# PMTP METRICS COLLECTOR — Métricas SHM en Tiempo Real
# Proyecto: PMTP (Polydim Memory Tensor Protocol)
# Autor: Ariel García Traba — Independent Research / POLYDIM-EinsofOS
# ============================================================================
"""
PmtpMetricsCollector: subsistema de métricas SHM en tiempo real, thread-safe.
Expuesto como `bus.metrics` (property de PmtpShmBus).
"""

import time
import threading
from collections import deque
from typing import Dict, Deque, Tuple


class PmtpMetricsCollector:
    """
    Colector de métricas de memoria compartida en tiempo real.

    Métricas disponibles:
      - active_leases()           → int   : slabs activos (no liberados)
      - total_bytes_allocated()   → int   : bytes totales en slabs activos
      - lease_age_histogram()     → dict  : distribución de edades de slabs
      - mac_verification_rate()   → float : tasa de MACs exitosos (ventana 60s)
      - throughput_bps()          → float : bytes/seg escritos (ventana 10s)
    """

    def __init__(self, bus: "PmtpShmBus"):  # type: ignore[name-defined]
        self._bus = bus
        self._lock = threading.Lock()

        # Ventana deslizante MAC verifications: (timestamp, success: bool)
        self._mac_events: Deque[Tuple[float, bool]] = deque()
        self._MAC_WINDOW_S = 60.0

        # Ventana deslizante throughput: (timestamp, bytes)
        self._throughput_events: Deque[Tuple[float, int]] = deque()
        self._THROUGHPUT_WINDOW_S = 10.0

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def _snapshot_slabs(self):
        bus_lock = getattr(self._bus, "_local_lock", None) or getattr(self._bus, "_bus_lock", None)
        if bus_lock is not None:
            with bus_lock:
                return [dict(info) for info in self._bus.slabs.values()]
        return [dict(info) for info in self._bus.slabs.values()]

    def active_leases(self) -> int:
        """Número de slabs activos (no marcados como released)."""
        snap = self._snapshot_slabs()
        return sum(1 for info in snap if not info.get("released", False))

    def total_bytes_allocated(self) -> int:
        """Bytes totales ocupados por slabs activos (payload * 2 slots + header)."""
        try:
            from .pmtp_types import HEADER_COMPACT_SIZE
        except ImportError:
            from pmtp_types import HEADER_COMPACT_SIZE
        snap = self._snapshot_slabs()
        total = 0
        for info in snap:
            if not info.get("released", False):
                total += HEADER_COMPACT_SIZE + 2 * info.get("payload_bytes", 0)
        return total

    def lease_age_histogram(self) -> Dict[str, int]:
        """
        Histograma de edades de slabs activos.
        Buckets: '<1s', '1-5s', '5-30s', '>30s'
        """
        now = time.monotonic()
        now_ns = time.time_ns()
        buckets = {"<1s": 0, "1-5s": 0, "5-30s": 0, ">30s": 0}
        for info in self._snapshot_slabs():
            if info.get("released", False):
                continue
            acquired = info.get("acquired_at", None)
            if acquired is None:
                pub_ns = info.get("published_at_ns", None)
                if pub_ns is None:
                    continue
                age = (now_ns - pub_ns) / 1e9
            else:
                age = now - acquired

            if age < 1.0:
                buckets["<1s"] += 1
            elif age < 5.0:
                buckets["1-5s"] += 1
            elif age < 30.0:
                buckets["5-30s"] += 1
            else:
                buckets[">30s"] += 1
        return buckets

    def mac_verification_rate(self) -> float:
        """
        Porcentaje de verificaciones MAC exitosas en la última ventana de 60s.
        Retorna 100.0 si no hay eventos registrados (ningún fallo conocido).
        """
        cutoff = time.monotonic() - self._MAC_WINDOW_S
        with self._lock:
            # Limpiar eventos viejos
            while self._mac_events and self._mac_events[0][0] < cutoff:
                self._mac_events.popleft()
            if not self._mac_events:
                return 100.0
            successes = sum(1 for _, ok in self._mac_events if ok)
            return 100.0 * successes / len(self._mac_events)

    def throughput_bps(self) -> float:
        """
        Bytes por segundo escritos en la ventana deslizante de 10s.
        """
        cutoff = time.monotonic() - self._THROUGHPUT_WINDOW_S
        with self._lock:
            while self._throughput_events and self._throughput_events[0][0] < cutoff:
                self._throughput_events.popleft()
            if not self._throughput_events:
                return 0.0
            total_bytes = sum(b for _, b in self._throughput_events)
            # Ventana efectiva entre primer y último evento (mín 1s para evitar ÷0)
            if len(self._throughput_events) == 1:
                window = self._THROUGHPUT_WINDOW_S
            else:
                window = max(
                    self._throughput_events[-1][0] - self._throughput_events[0][0],
                    0.001
                )
            return total_bytes / window

    # ------------------------------------------------------------------
    # Métodos internos para registrar eventos (llamados desde el bus)
    # ------------------------------------------------------------------

    def _record_mac_event(self, success: bool) -> None:
        """Registra resultado de verificación MAC."""
        with self._lock:
            self._mac_events.append((time.monotonic(), success))

    def _record_write(self, num_bytes: int) -> None:
        """Registra escritura de bytes para throughput."""
        with self._lock:
            self._throughput_events.append((time.monotonic(), num_bytes))


def measure_unembedding_orthogonal_energy(
    hidden_states: "Any",
    unembedding_matrix: "Any",
    rank_tol: float = 1e-10,
) -> dict:
    """
    Cuantifica la Energía Latente Ortogonal al Unembedding ('Steerable Before Decodable',
    Zenodo #113290 + Composition Gap arXiv:2612.12575 / #94417).

    Sea H in R^{N x D} una trayectoria latente y W_U in R^{V x D} la matriz de unembedding 1D.
    Cuando dim(rowspan(W_U)) = r_U < D (o bajo cuello de botella efectivo de decodificación),
    todo componente en H_perp = H (I_D - Q_U Q_U^T) es aniquilado irreversiblemente por
    cualquier canal de tokens 1D (logits = H W_U^T), mientras que PMTP Ghost/Helena lo
    transporte con pérdida cero.
    """
    import math
    import numpy as np

    H = np.asarray(hidden_states, dtype=np.float64)
    W_U = np.asarray(unembedding_matrix, dtype=np.float64)
    if H.ndim == 1:
        H = H.reshape(1, -1)
    if H.ndim != 2 or W_U.ndim != 2:
        raise ValueError("Fail-closed: hidden_states y unembedding_matrix deben ser matrices 2D.")
    if not (bool(np.all(np.isfinite(H))) and bool(np.all(np.isfinite(W_U)))):
        raise ValueError("Fail-closed: NaN o Inf detectado en hidden_states o unembedding_matrix.")
    if H.shape[1] != W_U.shape[1]:
        raise ValueError(f"Dimensión latente incompatible: H={H.shape} vs W_U={W_U.shape}")

    def _neumaier_sq(arr: np.ndarray) -> float:
        s = 0.0
        c = 0.0
        for val in (arr * arr).ravel():
            v = float(val)
            t = s + v
            if abs(s) >= abs(v):
                c += (s - t) + v
            else:
                c += (v - t) + s
            s = t
        return max(0.0, float(s + c))

    total_sq = _neumaier_sq(H)
    if total_sq <= 0.0:
        raise ValueError("Fail-closed: trayectoria latente H nula.")

    # Base ortonormal Stiefel del subespacio decodificable rowspan(W_U) subset R^D
    _, S, Vt = np.linalg.svd(W_U, full_matrices=False)
    if S.size == 0 or float(S[0]) <= 0.0:
        r_u = 0
        Q_U = np.zeros((H.shape[1], 0), dtype=np.float64)
    else:
        cutoff = max(float(rank_tol) * float(S[0]), float(np.finfo(np.float64).eps) * max(W_U.shape) * float(S[0]))
        r_u = int(np.sum(S > cutoff))
        Q_U = Vt[:r_u, :].T  # (D, r_u) in St(r_u, D)

    if r_u > 0:
        stiefel_defect = float(np.max(np.abs(Q_U.T @ Q_U - np.eye(r_u, dtype=np.float64))))
        H_decodable = (H @ Q_U) @ Q_U.T
    else:
        stiefel_defect = 0.0
        H_decodable = np.zeros_like(H)

    H_orthogonal = H - H_decodable
    # Verificar que H_orthogonal anula exactamente los logits 1D: ||H_orthogonal @ W_U^T||_F
    logit_leak = math.sqrt(_neumaier_sq(H_orthogonal @ W_U.T)) / max(math.sqrt(_neumaier_sq(W_U)), 1e-30)

    dec_sq = _neumaier_sq(H_decodable)
    orth_sq = _neumaier_sq(H_orthogonal)
    parseval_rel_err = abs((dec_sq + orth_sq) - total_sq) / total_sq

    return {
        "latent_dim": int(H.shape[1]),
        "unembed_effective_rank": r_u,
        "orthogonal_dark_dim": int(H.shape[1] - r_u),
        "decodable_energy_ratio": float(dec_sq / total_sq),
        "orthogonal_dark_energy_ratio": float(orth_sq / total_sq),
        "parseval_relative_error": float(parseval_rel_err),
        "basis_stiefel_defect": stiefel_defect,
        "orthogonal_1d_logit_leak": float(logit_leak),
    }
