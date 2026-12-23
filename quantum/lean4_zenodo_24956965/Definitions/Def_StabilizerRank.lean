import Mathlib.Data.Complex.Basic
import Mathlib.LinearAlgebra.Matrix.ConjTranspose
import Mathlib.LinearAlgebra.UnitaryGroup

/-!
# Definitions.Def_StabilizerRank

Reconstructed base definitions for `StabExtentRank` (Sinha & Lovitz, arXiv:2610.06819v1;
Prove2Me Mission `3c793571-c6d6-4710-931f-f9a030c95f78`) matching the exact types and
signatures consumed by `zenodo.24956965` (`Lemma2_2`, `Lemma2_13`, `Lemma2_15`, `Lemma5_5`).
-/

open Matrix

namespace StabilizerRank

/-- Bitstring indexing `n` qubits. -/
abbrev Bits (n : ℕ) := Fin n → Bool

/-- Pure `n`-qubit state vector over `ℂ`. -/
abbrev QState (n : ℕ) := Bits n → ℂ

/-- Linear operator on `n` qubits represented as a `2^n × 2^n` complex matrix. -/
abbrev Op (n : ℕ) := Matrix (Bits n) (Bits n) ℂ

/-- Computational basis zero state `|0^n⟩`. -/
def zeroState (n : ℕ) : QState n :=
  fun x => if x = fun _ => false then 1 else 0

/-- Unsigned `n`-qubit Pauli operator `X^a Z^b` up to phase. -/
noncomputable def pauliMatrix {n : ℕ} (a b : Bits n) : Op n :=
  Matrix.of fun y x =>
    if y = fun i => xor (a i) (x i) then
      (-1 : ℂ) ^ (Finset.univ.filter fun i => b i && x i).card
    else 0

/-- Membership in the `n`-qubit Pauli group `i^c X^a Z^b`. -/
def IsPauli {n : ℕ} (P : Op n) : Prop :=
  ∃ (c : Fin 4) (a b : Bits n), P = Complex.I ^ c.val • pauliMatrix a b

/-- Unitary matrix normalizing the `n`-qubit Pauli group by conjugation. -/
def IsCliffordUnitary {n : ℕ} (U : Op n) : Prop :=
  U ∈ Matrix.unitaryGroup (Bits n) ℂ ∧ ∀ P : Op n, IsPauli P → IsPauli (U * P * star U)

/-- Pure `n`-qubit stabilizer state: image of `|0^n⟩` under a Clifford unitary. -/
def IsStabilizerState {n : ℕ} (s : QState n) : Prop :=
  ∃ U : Op n, IsCliffordUnitary U ∧ s = U *ᵥ zeroState n

end StabilizerRank
