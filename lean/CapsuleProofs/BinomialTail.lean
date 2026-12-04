import Mathlib

/-!
# The convention v2 thresholds

Under convention v2 each of `N` daily headers matches its target with probability
`p = 2⁻¹⁶`, independently, so the number of exact matches `K` is binomial and the reported
p-value for `K` matches is the tail `P(K' ≥ K) = ∑_{j ≥ K} C(N,j) pʲ (1-p)^(N-j)`.

`binom_tail_le` proves the bound `P(K' ≥ k) ≤ C(N,k) pᵏ` for any `p ∈ [0,1]`: the chance of at
least `k` successes is at most the expected number of `k`-element sets of successes.

With the 2,998 headers scored in run 4 (2,717 NIST days and 281 CURBy-Q days):
* `two_matches_bound`, `two_matches_three_sigma`: two exact matches give p ≤ 1.0460×10⁻³, below
  the one-sided 3σ level 1.3499×10⁻³;
* `four_matches_bound`, `four_matches_five_sigma`: four exact matches give p ≤ 1.8211×10⁻⁷, below
  the one-sided 5σ level 2.8665×10⁻⁷.
The bounds are upper bounds on the exact p-values (1.0147×10⁻³ and 1.7558×10⁻⁷), so the
conclusions hold for the exact values too. The 3σ and 5σ levels are the standard normal tail
values, taken here as given constants.
-/

namespace CapsuleProofs

/-- Probability of exactly `j` successes in `N` trials with success probability `p`. -/
noncomputable def bterm (N : ℕ) (p : ℝ) (j : ℕ) : ℝ :=
  (N.choose j : ℝ) * p ^ j * (1 - p) ^ (N - j)

/-- `bterm` weighted by the number of `k`-element subsets of `j` successes. -/
noncomputable def gterm (N k : ℕ) (p : ℝ) (j : ℕ) : ℝ :=
  (N.choose j : ℝ) * (j.choose k : ℝ) * p ^ j * (1 - p) ^ (N - j)

/-- Expected number of `k`-element sets of successes: `∑ⱼ C(N,j) C(j,k) pʲ (1-p)^(N-j) = C(N,k) pᵏ`. -/
theorem sum_gterm {N k : ℕ} (hk : k ≤ N) (p : ℝ) :
    ∑ j ∈ Finset.range (N + 1), gterm N k p j = (N.choose k : ℝ) * p ^ k := by
  rw [← Finset.sum_range_add_sum_Ico _ (show k ≤ N + 1 by omega)]
  have hlow : ∑ j ∈ Finset.range k, gterm N k p j = 0 := by
    apply Finset.sum_eq_zero
    intro j hj
    have hjk : j < k := Finset.mem_range.mp hj
    simp [gterm, Nat.choose_eq_zero_of_lt hjk]
  rw [hlow, zero_add, Finset.sum_Ico_eq_sum_range, show N + 1 - k = N - k + 1 by omega]
  have hterm : ∀ i ∈ Finset.range (N - k + 1), gterm N k p (k + i)
      = (N.choose k : ℝ) * p ^ k * (p ^ i * (1 - p) ^ (N - k - i) * ((N - k).choose i : ℝ)) := by
    intro i _
    have hc : N.choose (k + i) * (k + i).choose k = N.choose k * (N - k).choose i := by
      rw [Nat.choose_mul (Nat.le_add_right k i), Nat.add_sub_cancel_left]
    have hcR : (N.choose (k + i) : ℝ) * ((k + i).choose k : ℝ)
        = (N.choose k : ℝ) * ((N - k).choose i : ℝ) := by
      exact_mod_cast hc
    have hexp : N - (k + i) = N - k - i := by omega
    unfold gterm
    rw [hexp, pow_add, hcR]
    ring
  rw [Finset.sum_congr rfl hterm, ← Finset.mul_sum, ← add_pow,
    show p + (1 - p) = (1 : ℝ) by ring, one_pow, mul_one]

/-- **Tail bound.** `P(at least k successes) ≤ C(N,k) pᵏ`. -/
theorem binom_tail_le {N k : ℕ} (hk : k ≤ N) {p : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) :
    ∑ j ∈ (Finset.range (N + 1)).filter (fun j => k ≤ j), bterm N p j
      ≤ (N.choose k : ℝ) * p ^ k := by
  have hq : 0 ≤ 1 - p := by linarith
  calc ∑ j ∈ (Finset.range (N + 1)).filter (fun j => k ≤ j), bterm N p j
      ≤ ∑ j ∈ (Finset.range (N + 1)).filter (fun j => k ≤ j), gterm N k p j := by
        apply Finset.sum_le_sum
        intro j hj
        have hkj : k ≤ j := (Finset.mem_filter.mp hj).2
        have hc' : 1 ≤ j.choose k := by
          have := Nat.choose_pos hkj
          omega
        have hc : (1 : ℝ) ≤ (j.choose k : ℝ) := by exact_mod_cast hc'
        have hnn : 0 ≤ bterm N p j :=
          mul_nonneg (mul_nonneg (Nat.cast_nonneg _) (pow_nonneg hp0 _)) (pow_nonneg hq _)
        calc bterm N p j = bterm N p j * 1 := by ring
          _ ≤ bterm N p j * (j.choose k : ℝ) := mul_le_mul_of_nonneg_left hc hnn
          _ = gterm N k p j := by unfold bterm gterm; ring
    _ ≤ ∑ j ∈ Finset.range (N + 1), gterm N k p j :=
        Finset.sum_le_sum_of_subset_of_nonneg (Finset.filter_subset _ _)
          (fun j _ _ => mul_nonneg (mul_nonneg (mul_nonneg (Nat.cast_nonneg _)
            (Nat.cast_nonneg _)) (pow_nonneg hp0 _)) (pow_nonneg hq _))
    _ = (N.choose k : ℝ) * p ^ k := sum_gterm hk p

theorem choose_2998_4 : Nat.choose 2998 4 = 3359276605755 := by
  rw [Nat.choose_eq_descFactorial_div_factorial]
  norm_num [Nat.descFactorial_succ, Nat.factorial_succ]

theorem choose_2998_2 : Nat.choose 2998 2 = 4492503 := by
  rw [Nat.choose_eq_descFactorial_div_factorial]
  norm_num [Nat.descFactorial_succ, Nat.factorial_succ]

/-- Run 4: four exact matches in 2,998 headers would have p ≤ 1.8211×10⁻⁷. -/
theorem four_matches_bound :
    ∑ j ∈ (Finset.range (2998 + 1)).filter (fun j => 4 ≤ j), bterm 2998 (1 / 65536) j
      ≤ (18211 / 100000000000 : ℝ) := by
  refine (binom_tail_le (by norm_num) (by norm_num) (by norm_num)).trans ?_
  rw [choose_2998_4]
  norm_num

/-- So four exact matches reach the one-sided 5σ level 2.8665×10⁻⁷. -/
theorem four_matches_five_sigma :
    ∑ j ∈ (Finset.range (2998 + 1)).filter (fun j => 4 ≤ j), bterm 2998 (1 / 65536) j
      ≤ (28665 / 100000000000 : ℝ) :=
  four_matches_bound.trans (by norm_num)

/-- Run 4: two exact matches in 2,998 headers would have p ≤ 1.0460×10⁻³. -/
theorem two_matches_bound :
    ∑ j ∈ (Finset.range (2998 + 1)).filter (fun j => 2 ≤ j), bterm 2998 (1 / 65536) j
      ≤ (10460 / 10000000 : ℝ) := by
  refine (binom_tail_le (by norm_num) (by norm_num) (by norm_num)).trans ?_
  rw [choose_2998_2]
  norm_num

/-- So two exact matches reach the one-sided 3σ level 1.3499×10⁻³. -/
theorem two_matches_three_sigma :
    ∑ j ∈ (Finset.range (2998 + 1)).filter (fun j => 2 ≤ j), bterm 2998 (1 / 65536) j
      ≤ (13499 / 10000000 : ℝ) :=
  two_matches_bound.trans (by norm_num)

end CapsuleProofs
