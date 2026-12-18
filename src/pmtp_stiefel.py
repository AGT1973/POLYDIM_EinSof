# ============================================================================
# PMTP STIEFEL UNIVERSAL ADAPTER — COMPATIBILITY SHIM (V1.0 SOTA)
# Fuente única de verdad canónica: `pmtp/pmtp_stiefel.py`
# ============================================================================

from typing import Tuple
import numpy as np

from pmtp.pmtp_stiefel import PmtpStiefelAdapter as _CanonicalPmtpStiefelAdapter


class PmtpStiefelAdapter(_CanonicalPmtpStiefelAdapter):
    """Compatibilidad legacy que delega al adaptador canónico `pmtp.pmtp_stiefel.PmtpStiefelAdapter`."""

    def project_to_spherical(self, h: np.ndarray) -> Tuple[np.ndarray, float]:
        """
        Proyección Dirección-Amplitud `(u, rho)` sobre S^(r-1) con regularización suave C^inf (T-MP16).

        Why:
            Delega sin duplicación a `pmtp.pmtp_stiefel.PmtpStiefelAdapter.project_to_spherical`,
            pre-escalando `z_raw = h @ W` por `max_abs = max(|z_raw|)` y suma compensada `math.fsum`
            para evitar overflow intermedio y rechazar entradas no finitas (`NaN`/`Inf`).
        Bound:
            Rechaza `h` o `z_raw` no finitos (`ValueError`, fail-closed); para `||z_raw||_2` representable,
            garantiza `| ||u||_2 - 1.0 | <= 1e-15` fuera del entorno regularizado `eps_smooth = 1e-12`.
        Silicon Witness:
            `tests/test_redteam_council_20261216.py::test_legacy_project_to_spherical_fail_closed`
            y `tests/test_kvmark_and_numeric_remediation.py`.
        """
        return super().project_to_spherical(h)


__all__ = ["PmtpStiefelAdapter"]
