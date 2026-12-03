import numpy as np
from pmtp import PmtpAdmissibilityGate


def test_gate1_rejects_uncompilable_or_nonfinite():
    gate = PmtpAdmissibilityGate()
    x = np.array([[1.0], [0.0]], dtype=np.float64)
    v_mth = gate.evaluate(x, reference=x, mth_compilable=False)
    assert not v_mth.admitted and not v_mth.gate1_compilable

    x_nan = np.array([[np.nan], [0.0]], dtype=np.float64)
    v_nan = gate.evaluate(x_nan, reference=x)
    assert not v_nan.admitted and not v_nan.gate1_compilable


def test_gate2_rejects_non_stiefel():
    gate = PmtpAdmissibilityGate()
    x_bad = np.array([[2.0], [0.0]], dtype=np.float64)
    ref = np.array([[1.0], [0.0]], dtype=np.float64)
    v = gate.evaluate(x_bad, reference=ref)
    assert not v.admitted and v.gate1_compilable and not v.gate2_stiefel_valid


def test_perplexity_counterexample_st12_rotation_rejected():
    """
    Contraejemplo St(1,2): Q = [[0, -1], [1, 0]] mantiene St(1,2) valido
    pero invierte etiquetas de clasificacion; Gate 3 debe rechazarlo.
    """
    gate = PmtpAdmissibilityGate()
    x0 = np.array([[1.0], [0.0]], dtype=np.float64)
    Q = np.array([[0.0, -1.0], [1.0, 0.0]], dtype=np.float64)
    qx0 = Q @ x0

    v = gate.evaluate(qx0, reference=x0, mode="basis_fixed")
    assert v.gate1_compilable and v.gate2_stiefel_valid
    assert not v.gate3_semantic_aligned
    assert not v.admitted


def test_perplexity_counterexample_ok_gauge_ambiguity():
    """
    Ambiguedad de gauge U -> UQ (Q in O(k)):
    - basis_fixed debe rechazar intercambio de columnas (evita swap semantico).
    - grassmann_quotient debe admitir porque el subespacio Gr(k,D) es identico.
    """
    gate = PmtpAdmissibilityGate()
    U = np.eye(4, 2, dtype=np.float64)
    Q_swap = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float64)
    UQ = U @ Q_swap

    v_basis = gate.evaluate(UQ, reference=U, mode="basis_fixed")
    assert v_basis.gate2_stiefel_valid
    assert not v_basis.admitted

    v_grass = gate.evaluate(UQ, reference=U, mode="grassmann_quotient")
    assert v_grass.admitted
    assert v_grass.grassmann_distance <= 1e-12


def test_canonical_gauge_fix_resolves_antipodal_sign():
    u = np.array([[-1.0], [0.0]], dtype=np.float64)
    u_fixed = PmtpAdmissibilityGate.canonical_gauge_fix(u)
    assert u_fixed[0, 0] == 1.0
