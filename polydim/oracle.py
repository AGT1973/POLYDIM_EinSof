# polydim/oracle.py
import math
import numpy as np


class StiefelOracle:
    """
    Oráculo de Certificación Geométrica sobre la variedad de Stiefel St(D, K).
    Evalúa ||X^T X - I_K||_F con decisión formal de 3 estados (ACCEPT, REJECT, REFINE)
    conforme al arbitraje de la Etapa 21 de Perplexity Sonar-Pro (P28).
    """
    @staticmethod
    def audit(tensor_data: np.ndarray, tol: float = 1e-10) -> dict:
        raw = np.asarray(tensor_data)
        if raw.dtype.kind not in ("f", "i", "u") or raw.ndim not in (1, 2) or raw.size == 0:
            return {
                "verdict": "REJECT",
                "frobenius_error": float("inf"),
                "max_norm_error": float("inf"),
                "max_orthogonality_error": float("inf"),
                "tolerance": float(tol),
                "d": 0 if raw.ndim < 1 else int(raw.shape[0]),
                "k": 0 if raw.ndim < 2 else int(raw.shape[1]),
                "is_valid": False,
            }

        X = np.asarray(raw, dtype=np.float64)
        if X.ndim == 1:
            X = X.reshape(-1, 1)
        D, K = int(X.shape[0]), int(X.shape[1])
        if K < 1 or D < K or not bool(np.all(np.isfinite(X))):
            return {
                "verdict": "REJECT",
                "frobenius_error": float("inf"),
                "max_norm_error": float("inf"),
                "max_orthogonality_error": float("inf"),
                "tolerance": float(tol),
                "d": D,
                "k": K,
                "is_valid": False,
            }

        G = np.dot(X.T, X)
        I_K = np.eye(K, dtype=np.float64)

        diff = G - I_K
        frob_err = float(np.linalg.norm(diff, ord="fro"))
        max_diag_err = float(np.max(np.abs(np.diag(G) - 1.0)))
        max_off_diag = float(np.max(np.abs(diff - np.diag(np.diag(diff))))) if K > 1 else 0.0

        if not (math.isfinite(frob_err) and math.isfinite(max_diag_err) and math.isfinite(max_off_diag)):
            verdict = "REJECT"
        elif frob_err <= tol:
            verdict = "ACCEPT"
        elif frob_err > tol * 100.0:
            verdict = "REJECT"
        else:
            verdict = "REFINE"

        return {
            "verdict": verdict,
            "frobenius_error": frob_err,
            "max_norm_error": max_diag_err,
            "max_orthogonality_error": max_off_diag,
            "tolerance": float(tol),
            "d": D,
            "k": K,
            "is_valid": (verdict == "ACCEPT"),
        }
