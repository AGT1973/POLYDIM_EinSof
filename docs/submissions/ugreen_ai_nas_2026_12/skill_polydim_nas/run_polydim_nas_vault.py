"""POLYDIM-Vault NAS UGOS Skill Entrypoint (100% Offline, Fail-Closed)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any


def validate_and_normalize_payload(payload: Any, *, max_depth: int = 16) -> dict[str, Any]:
    """Fail-closed boundary validator inspired by MathesisDuckVM."""
    def _walk(obj: Any, depth: int) -> list[float]:
        if depth > max_depth:
            raise ValueError(f"Nesting depth exceeds max_depth={max_depth}")
        if obj is None or isinstance(obj, bool):
            raise TypeError(f"Disallowed boundary type: {type(obj).__name__}")
        if isinstance(obj, (int, float)):
            val = float(obj)
            if not math.isfinite(val):
                raise ValueError("Non-finite float (NaN/Inf) rejected")
            if isinstance(obj, int) and abs(obj) > (1 << 53):
                raise ValueError("Integer exceeds exact float64 bound (2^53)")
            return [val]
        if isinstance(obj, list):
            if not obj:
                raise ValueError("Empty list rejected")
            out: list[float] = []
            for item in obj:
                out.extend(_walk(item, depth + 1))
            return out
        if isinstance(obj, dict):
            out = []
            for k in sorted(obj.keys()):
                if not isinstance(k, str):
                    raise TypeError("Non-string dict key rejected")
                out.extend(_walk(obj[k], depth + 1))
            return out
        raise TypeError(f"Unsupported payload type: {type(obj).__name__}")

    vec = _walk(payload, 0)
    norm_sq = math.fsum(x * x for x in vec)
    if norm_sq <= 0.0:
        return {"status": "FALLBACK_UTF8", "reason": "zero_norm_vector", "dim": len(vec)}
    inv_norm = 1.0 / math.sqrt(norm_sq)
    unit = [x * inv_norm for x in vec]
    defect = abs(math.fsum(u * u for u in unit) - 1.0)
    if defect > 1e-12:
        return {"status": "FALLBACK_UTF8", "reason": f"stiefel_defect={defect:.2e}", "dim": len(vec)}
    return {"status": "ADMITTED_STIEFEL", "dim": len(unit), "unit_defect": defect, "unit_vector": unit}


if __name__ == "__main__":
    sample = {"doc_id": [1.0, 2.0, 3.0, 4.0]}
    print(json.dumps(validate_and_normalize_payload(sample), indent=2))
