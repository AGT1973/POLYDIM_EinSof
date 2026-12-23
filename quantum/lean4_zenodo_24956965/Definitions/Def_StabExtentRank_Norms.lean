import Mathlib.Order.ConditionallyCompleteLattice.Basic
import Definitions.Def_StabilizerRank
import Definitions.Def_StabExtentRank_Basic

/-!
# Definitions.Def_StabExtentRank_Norms

Reconstructed stabilizer fidelity `F_S`, `ℓ₁`-stabilizer coefficient norm `Λ_S`,
and stabilizer extent `ξ = Λ_S²` matching `Lemma2_13_OverlapBound.lean`.
-/

open StabilizerRank

namespace StabExtentRank

/-- Stabilizer fidelity `F_S(ϕ) = sup_{s ∈ Stab} |⟨s, ϕ⟩|²`. -/
noncomputable def stabFid {n : ℕ} (ϕ : QState n) : ℝ :=
  sSup {r : ℝ | ∃ s : QState n, IsStabilizerState s ∧ r = ‖inner s ϕ‖ ^ 2}

/-- Stabilizer `ℓ₁` coefficient norm `Λ_S(v) = inf { ∑_j |c_j| : v = ∑_j c_j s_j, s_j ∈ Stab }`. -/
noncomputable def lamS {n : ℕ} (v : QState n) : ℝ :=
  sInf {r : ℝ | ∃ (m : ℕ) (c : Fin m → ℂ) (s : Fin m → QState n),
    (∀ j, IsStabilizerState (s j)) ∧ v = ∑ j, c j • s j ∧ r = ∑ j, ‖c j‖}

/-- Stabilizer extent `ξ(v) = Λ_S(v)²`. -/
noncomputable def extent {n : ℕ} (v : QState n) : ℝ :=
  lamS v ^ 2

end StabExtentRank
