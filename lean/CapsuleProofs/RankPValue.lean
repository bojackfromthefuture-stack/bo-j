import Mathlib

/-!
# The control-salt rank p-value is valid

Every run scores the real target and `n` fresh control salts, then reports the rank p-value
`(#controls scoring at least as high as the real target + 1) / (n + 1)`. Writing `s` for all
`n + 1` scores (the real one included), that numerator is `#{j ∈ s | score i ≤ score j}` for the
real index `i`, since `i` counts itself.

If nothing distinguishes the real target from the controls (the null hypothesis: the salts
are drawn the same way, so all orders of the `n + 1` scores are equally likely), the real
index is equally likely to be any of the `n + 1`. The theorem below shows that at most `k` of
them have numerator `≤ k`, whatever the scores and ties, so the chance that the rank p-value
is at most `k / (n + 1)` is at most `k / (n + 1)`: the p-value is valid (never too small).
-/

namespace CapsuleProofs

/-- At most `k` indices have at most `k` scores (themselves included) at or above their own. -/
theorem rank_count_le {ι : Type*} (s : Finset ι) (score : ι → ℝ) (k : ℕ) :
    (s.filter (fun i => (s.filter (fun j => score i ≤ score j)).card ≤ k)).card ≤ k := by
  rcases (s.filter (fun i => (s.filter (fun j => score i ≤ score j)).card ≤ k)).eq_empty_or_nonempty
    with h | h
  · rw [h, Finset.card_empty]
    exact Nat.zero_le k
  · obtain ⟨i₀, hi₀, hmin⟩ :=
      (s.filter (fun i => (s.filter (fun j => score i ≤ score j)).card ≤ k)).exists_min_image
        score h
    have hsub : s.filter (fun i => (s.filter (fun j => score i ≤ score j)).card ≤ k)
        ⊆ s.filter (fun j => score i₀ ≤ score j) := by
      intro x hx
      exact Finset.mem_filter.mpr ⟨(Finset.mem_filter.mp hx).1, hmin x hx⟩
    exact (Finset.card_le_card hsub).trans (Finset.mem_filter.mp hi₀).2

/-- The same statement as a probability: if the real index is uniform over the `#s` scores,
the chance that its rank count is at most `k` is at most `k / #s`. -/
theorem rank_pvalue_valid {ι : Type*} (s : Finset ι) (score : ι → ℝ) (k : ℕ) :
    ((s.filter (fun i => (s.filter (fun j => score i ≤ score j)).card ≤ k)).card : ℝ) / s.card
      ≤ (k : ℝ) / s.card := by
  have h := rank_count_le s score k
  have h' : ((s.filter (fun i => (s.filter (fun j => score i ≤ score j)).card ≤ k)).card : ℝ)
      ≤ (k : ℝ) := by exact_mod_cast h
  exact div_le_div_of_nonneg_right h' (Nat.cast_nonneg _)

end CapsuleProofs
