# -*- coding: utf-8 -*-
"""
Cayley-Dickson & Clifford Algebra Signature-Dispatched Oracle (SOTA 126327)
===========================================================================
Implements exact recursive Cayley-Dickson algebras up to D=64 (R, C, H, O, S,
Trigintaduonions, Hexacontatetraonions) and Clifford algebras Cl(p, q) up to
2^(p+q) <= 64, with analytic left/right multiplication Jacobians and
algebra-signature-dispatched invariant verification:
  - R, C, H, Cl(p, q): Associativity + metric anticommutativity
  - O (D=8): Alternativity + Moufang identities + normed division + non-assoc witness
  - S (D>=16): Power-associativity + Flexible identity + zero-divisor witness
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, Tuple
import numpy as np


def _as_finite_vec(x: np.ndarray, dim: int, name: str) -> np.ndarray:
    arr = np.asarray(x, dtype=np.float64).reshape(-1)
    if arr.shape != (dim,) or not bool(np.all(np.isfinite(arr))):
        raise ValueError(f"{name} must be finite FP64 vector of length {dim}, got {arr.shape}")
    return arr


def _fsum_sq(arr: np.ndarray) -> float:
    return math.fsum((arr * arr).tolist())


@dataclass(frozen=True)
class AlgebraLawReport:
    algebra_name: str
    dimension: int
    associative: bool
    alternative: bool
    power_associative: bool
    flexible: bool
    has_zero_divisors: bool
    max_law_residual: float
    jacobian_residual: float
    non_associativity_witness: float
    zero_divisor_product_norm: float


class CayleyDicksonAlgebra:
    """Exact recursive Cayley-Dickson algebra of dimension D = 2**level (level in 0..6)."""

    _NAMES = {0: "R", 1: "C", 2: "H", 3: "O", 4: "S", 5: "CD32", 6: "CD64"}
    _TABLE_CACHE: Dict[int, Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

    def __init__(self, level: int) -> None:
        if not isinstance(level, int) or isinstance(level, bool) or not (0 <= level <= 6):
            raise ValueError(f"Cayley-Dickson level must be int in 0..6, got {level!r}")
        self.level = level
        self.dim = 1 << level
        self.name = self._NAMES[level]
        self._left_idx, self._left_sign, self._right_sign = self._get_tables(level)

    @classmethod
    def _build_sign_matrix(cls, level: int) -> np.ndarray:
        """Build exact D x D sign matrix S where e_i * e_j = S[i, j] * e_{i ^ j}."""
        if level == 0:
            return np.ones((1, 1), dtype=np.float64)
        sub = cls._build_sign_matrix(level - 1)
        h = 1 << (level - 1)
        conj_sign = np.ones(h, dtype=np.float64)
        if h > 1:
            conj_sign[1:] = -1.0
        # (a0, a1)(b0, b1) = (a0*b0 - conj(b1)*a1, b1*a0 + a1*conj(b0))
        s = np.empty((2 * h, 2 * h), dtype=np.float64)
        s[:h, :h] = sub
        s[:h, h:] = sub.T
        s[h:, :h] = sub * conj_sign[None, :]
        s[h:, h:] = -sub.T * conj_sign[None, :]
        return s

    @classmethod
    def _get_tables(cls, level: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        cached = cls._TABLE_CACHE.get(level)
        if cached is not None:
            return cached
        d = 1 << level
        s = cls._build_sign_matrix(level)
        k = np.arange(d, dtype=np.intp)[:, None]
        j = np.arange(d, dtype=np.intp)[None, :]
        kj = k ^ j
        # L_x[k, j] = x[k ^ j] * S[k ^ j, j]; R_y[k, i] = y[k ^ i] * S[i, k ^ i]
        left_sign = s[kj, j].astype(np.float64)
        right_sign = s[j, kj].astype(np.float64)
        entry = (kj, left_sign, right_sign)
        cls._TABLE_CACHE[level] = entry
        return entry

    def conj(self, x: np.ndarray) -> np.ndarray:
        v = _as_finite_vec(x, self.dim, "x").copy()
        if self.dim > 1:
            v[1:] = -v[1:]
        return v

    def norm_sq(self, x: np.ndarray) -> float:
        return _fsum_sq(_as_finite_vec(x, self.dim, "x"))

    def mul(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        va = _as_finite_vec(a, self.dim, "a")
        vb = _as_finite_vec(b, self.dim, "b")
        return (va[self._left_idx] * self._left_sign) @ vb

    def left_jacobian(self, x: np.ndarray) -> np.ndarray:
        """Exact matrix L_x such that L_x @ y == mul(x, y)."""
        vx = _as_finite_vec(x, self.dim, "x")
        return vx[self._left_idx] * self._left_sign

    def right_jacobian(self, y: np.ndarray) -> np.ndarray:
        """Exact matrix R_y such that R_y @ x == mul(x, y)."""
        vy = _as_finite_vec(y, self.dim, "y")
        return vy[self._left_idx] * self._right_sign

    def zero_divisor_witness(self) -> Tuple[np.ndarray, np.ndarray, float]:
        """Returns canonical non-zero (a, b, ||ab||) for D >= 16; empty-like zero norm=0 for D<=8."""
        if self.dim < 16:
            e0 = np.zeros(self.dim, dtype=np.float64)
            e0[0] = 1.0
            return e0, e0, float(np.linalg.norm(self.mul(e0, e0)))
        a = np.zeros(self.dim, dtype=np.float64)
        b = np.zeros(self.dim, dtype=np.float64)
        # Canonical sedenion zero-divisor pair embedded in dim >= 16: (e3 + e10) * (e6 - e15) == 0
        a[3] = 1.0
        a[10] = 1.0
        b[6] = 1.0
        b[15] = -1.0
        prod = self.mul(a, b)
        return a, b, math.sqrt(_fsum_sq(prod))


class CliffordAlgebra:
    """Real Clifford algebra Cl(p, q) with p + q <= 6 (dimension 2^(p+q) <= 64)."""

    def __init__(self, p: int, q: int = 0) -> None:
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (p, q)):
            raise ValueError("Signature (p, q) must be non-negative integers")
        if p + q > 6:
            raise ValueError(f"Cl(p, q) supports p + q <= 6 (dim <= 64), got {p}+{q}")
        self.p = p
        self.q = q
        self.n = p + q
        self.dim = 1 << self.n
        self.name = f"Cl({p},{q})"
        self._table = self._build_blade_table()

    def _blade_mul(self, m1: int, m2: int) -> Tuple[float, int]:
        # Count swaps needed to merge sorted basis indices m1 and m2
        swaps = 0
        for bit in range(self.n):
            if (m2 >> bit) & 1:
                higher_in_m1 = (m1 >> (bit + 1))
                swaps += higher_in_m1.bit_count()
        sign = -1.0 if (swaps & 1) else 1.0
        overlap = m1 & m2
        for bit in range(self.n):
            if (overlap >> bit) & 1:
                if bit >= self.p:
                    sign = -sign
        return sign, m1 ^ m2

    def _build_blade_table(self) -> Dict[Tuple[int, int], Tuple[float, int]]:
        return {(i, j): self._blade_mul(i, j) for i in range(self.dim) for j in range(self.dim)}

    def mul(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        va = _as_finite_vec(a, self.dim, "a")
        vb = _as_finite_vec(b, self.dim, "b")
        out = np.zeros(self.dim, dtype=np.float64)
        nz_a = np.nonzero(va)[0]
        nz_b = np.nonzero(vb)[0]
        for i in nz_a:
            ai = va[i]
            for j in nz_b:
                s, k = self._table[(int(i), int(j))]
                out[k] += s * ai * vb[j]
        return out

    def left_jacobian(self, x: np.ndarray) -> np.ndarray:
        vx = _as_finite_vec(x, self.dim, "x")
        eye = np.eye(self.dim, dtype=np.float64)
        return np.column_stack([self.mul(vx, eye[j]) for j in range(self.dim)])

    def right_jacobian(self, y: np.ndarray) -> np.ndarray:
        vy = _as_finite_vec(y, self.dim, "y")
        eye = np.eye(self.dim, dtype=np.float64)
        return np.column_stack([self.mul(eye[i], vy) for i in range(self.dim)])


def verify_algebra_laws(algebra: CayleyDicksonAlgebra | CliffordAlgebra, seed: int = 20261216, trials: int = 6) -> AlgebraLawReport:
    """
    Signature-dispatched algebraic verification oracle (Dissent Mitigation #1):
      - R, C, H, Cl(p,q): verifies associativity + anticommutation/metric laws.
      - O (D=8): verifies alternativity + Moufang + normed division + non-assoc witness.
      - CD >= 16: verifies power-associativity + flexible law + zero-divisor witness.
    """
    rng = np.random.default_rng(int(seed))
    d = algebra.dim
    max_law_res = 0.0
    max_jac_res = 0.0
    non_assoc_witness = 0.0

    for _ in range(int(trials)):
        a = rng.standard_normal(d) / math.sqrt(d)
        b = rng.standard_normal(d) / math.sqrt(d)
        c = rng.standard_normal(d) / math.sqrt(d)

        ab = algebra.mul(a, b)
        jac_l_err = float(np.linalg.norm(algebra.left_jacobian(a) @ b - ab))
        jac_r_err = float(np.linalg.norm(algebra.right_jacobian(b) @ a - ab))
        max_jac_res = max(max_jac_res, jac_l_err, jac_r_err)

        assoc_err = float(np.linalg.norm(algebra.mul(ab, c) - algebra.mul(a, algebra.mul(b, c))))
        non_assoc_witness = max(non_assoc_witness, assoc_err)

        if isinstance(algebra, CliffordAlgebra) or algebra.level <= 2:
            max_law_res = max(max_law_res, assoc_err)
        elif algebra.level == 3:  # Octonions: Alternativity + Moufang + normed division
            left_alt = float(np.linalg.norm(algebra.mul(algebra.mul(a, a), b) - algebra.mul(a, algebra.mul(a, b))))
            right_alt = float(np.linalg.norm(algebra.mul(algebra.mul(b, a), a) - algebra.mul(b, algebra.mul(a, a))))
            moufang = float(
                np.linalg.norm(
                    algebra.mul(c, algebra.mul(a, algebra.mul(c, b)))
                    - algebra.mul(algebra.mul(algebra.mul(c, a), c), b)
                )
            )
            norm_err = abs(math.sqrt(_fsum_sq(ab)) - math.sqrt(_fsum_sq(a)) * math.sqrt(_fsum_sq(b)))
            max_law_res = max(max_law_res, left_alt, right_alt, moufang, norm_err)
        else:  # Sedenions & higher (D >= 16): Power-associativity + Flexible identity
            a2 = algebra.mul(a, a)
            p_assoc_3 = float(np.linalg.norm(algebra.mul(a2, a) - algebra.mul(a, a2)))
            p_assoc_4 = float(np.linalg.norm(algebra.mul(a2, a2) - algebra.mul(algebra.mul(a2, a), a)))
            flex = float(np.linalg.norm(algebra.mul(ab, a) - algebra.mul(a, algebra.mul(b, a))))
            max_law_res = max(max_law_res, p_assoc_3, p_assoc_4, flex)

    if isinstance(algebra, CliffordAlgebra):
        # Verify Clifford generator metric e_i^2 = +/- 1 and e_i e_j + e_j e_i = 0
        for i in range(algebra.n):
            ei = np.zeros(d, dtype=np.float64)
            ei[1 << i] = 1.0
            ei2 = algebra.mul(ei, ei)
            expected = 1.0 if i < algebra.p else -1.0
            max_law_res = max(max_law_res, abs(float(ei2[0]) - expected), float(np.linalg.norm(ei2[1:])))
            for j in range(i + 1, algebra.n):
                ej = np.zeros(d, dtype=np.float64)
                ej[1 << j] = 1.0
                anti = algebra.mul(ei, ej) + algebra.mul(ej, ei)
                max_law_res = max(max_law_res, float(np.linalg.norm(anti)))

    is_assoc = isinstance(algebra, CliffordAlgebra) or algebra.level <= 2
    is_alt = is_assoc or algebra.level == 3
    has_zd = isinstance(algebra, CayleyDicksonAlgebra) and algebra.level >= 4
    zd_norm = 0.0
    if isinstance(algebra, CayleyDicksonAlgebra) and has_zd:
        _, _, zd_norm = algebra.zero_divisor_witness()

    return AlgebraLawReport(
        algebra_name=algebra.name,
        dimension=d,
        associative=is_assoc,
        alternative=is_alt,
        power_associative=True,
        flexible=True,
        has_zero_divisors=has_zd,
        max_law_residual=max_law_res,
        jacobian_residual=max_jac_res,
        non_associativity_witness=non_assoc_witness,
        zero_divisor_product_norm=zd_norm,
    )
