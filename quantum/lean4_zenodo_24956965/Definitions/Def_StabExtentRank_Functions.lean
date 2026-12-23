import Mathlib.Data.ZMod.Basic
import Mathlib.Analysis.Complex.Basic
import Mathlib.Analysis.SpecialFunctions.Pow.Real
import Mathlib.Order.ConditionallyCompleteLattice.Basic

/-!
# Definitions.Def_StabExtentRank_Functions

Reconstructed normalized Boolean/Fourier function-norm definitions on `𝔽₂ⁿ → ℂ`
matching `Lemma2_15_FunctionNorms.lean`.
-/

open scoped ComplexConjugate

namespace StabExtentRank

/-- Normalized inner product `⟨f, g⟩ = 2^{-n} ∑_{x ∈ 𝔽₂ⁿ} conj(f(x)) g(x)`. -/
noncomputable def fnInner {n : ℕ} (f g : (Fin n → ZMod 2) → ℂ) : ℂ :=
  ((2 : ℂ) ^ n)⁻¹ * ∑ x : Fin n → ZMod 2, conj (f x) * g x

/-- Normalized `L²` norm `‖f‖₂ = sqrt(2^{-n} ∑_{x ∈ 𝔽₂ⁿ} ‖f(x)‖²)`. -/
noncomputable def fnNorm2 {n : ℕ} (f : (Fin n → ZMod 2) → ℂ) : ℝ :=
  Real.sqrt (((2 : ℝ) ^ n)⁻¹ * ∑ x : Fin n → ZMod 2, ‖f x‖ ^ 2)

/-- Uniform (`L^∞`) norm `‖f‖_∞ = sup_{x ∈ 𝔽₂ⁿ} ‖f(x)‖`. -/
noncomputable def fnNormInf {n : ℕ} (f : (Fin n → ZMod 2) → ℂ) : ℝ :=
  ⨆ x : Fin n → ZMod 2, ‖f x‖

/-- Support `supp(f) = {x ∈ 𝔽₂ⁿ : f(x) ≠ 0}` as a `Finset`. -/
noncomputable def fnSupp {n : ℕ} (f : (Fin n → ZMod 2) → ℂ) : Finset (Fin n → ZMod 2) := by
  classical
  exact Finset.univ.filter fun x => f x ≠ 0

end StabExtentRank
