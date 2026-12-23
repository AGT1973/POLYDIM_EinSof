import Mathlib.Data.ZMod.Basic
import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.Analysis.Complex.Basic
import Definitions.Def_StabilizerRank

/-!
# Definitions.Def_StabExtentRank_Basic

Reconstructed Pauli-Weyl and Hilbert-space inner-product definitions matching
`Lemma2_2_PauliTraceTranspose.lean` and `Lemma2_13_OverlapBound.lean` from `zenodo.24956965`.
-/

open Matrix StabilizerRank
open scoped ComplexConjugate

namespace StabExtentRank

/-- Phase-space index `(a, b) ∈ 𝔽₂ⁿ × 𝔽₂ⁿ` for the `n`-qubit Hermitian Pauli basis. -/
abbrev PBar (n : ℕ) := (Fin n → ZMod 2) × (Fin n → ZMod 2)

/-- Conversion `ZMod 2 → Bool` sending `0 ↦ false`, `1 ↦ true`. -/
def bit (a : ZMod 2) : Bool := decide (a.val = 1)

/-- Single-qubit Hermitian Pauli matrix `σ(a, b) ∈ {I, Z, X, Y}` indexed by `ZMod 2 × ZMod 2`. -/
noncomputable def sigma1 (a b : ZMod 2) (y x : Bool) : ℂ :=
  if y = xor (bit a) x then
    Complex.I ^ (a.val * b.val) * (-1 : ℂ) ^ (b.val * x.toNat)
  else 0

/-- `n`-qubit Hermitian Pauli-Weyl operator `W_p = ⊗_i σ(a_i, b_i)`. -/
noncomputable def pauliW {n : ℕ} (p : PBar n) : Op n :=
  Matrix.of fun y x => ∏ i : Fin n, sigma1 (p.1 i) (p.2 i) (y i) (x i)

/-- Standard complex Hilbert-space inner product `⟨u, v⟩ = ∑_x conj(u_x) v_x`. -/
noncomputable def inner {n : ℕ} (u v : QState n) : ℂ :=
  ∑ x : Bits n, conj (u x) * v x

/-- Squared Euclidean norm `‖v‖² = ∑_x ‖v_x‖²`. -/
noncomputable def normSq {n : ℕ} (v : QState n) : ℝ :=
  ∑ x : Bits n, ‖v x‖ ^ 2

end StabExtentRank
