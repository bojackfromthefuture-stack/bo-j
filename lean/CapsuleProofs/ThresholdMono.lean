import CapsuleProofs.BinomialTail

/-!
# The 2030 thresholds never rise when fewer days are scored

CONVENTION_v3.txt section 6 scores `N` days, each matching its target with probability `p = 2⁻¹⁶`,
and reports `p(K) = P(K' ≥ K)` for `K' ~ Binomial(N, p)`; a result is evidence when that tail is at
most 1.35×10⁻³ and a candidate when it is at most 2.87×10⁻⁷. Its table gives, for each `N`, the
smallest `K` that reaches each level, and the letter says the thresholds "stay the same or fall"
when fewer days are scored. This file proves it, for any probability `p` and any level `α ≥ 0`:

* `tail_succ_succ`: conditioning on the last day, `P_{N+1}(≥ k+1) = p·P_N(≥ k) + (1-p)·P_N(≥ k+1)`;
* `tail_mono_N`: with more days the tail can only grow: `N ≤ N'` gives `P_N(≥ k) ≤ P_{N'}(≥ k)`;
* `reaches_of_more_days`: so any `K` that reaches a level with `N'` days also reaches it with fewer;
* `threshold_mono`: the smallest `K` that reaches the level is never larger with fewer days.

`tail N k p` is the same sum as in `binom_tail_le` (BinomialTail.lean).
-/

namespace CapsuleProofs

open Finset

/-- `P(K' ≥ k)` for `K' ~ Binomial(N, p)`. -/
noncomputable def tail (N k : ℕ) (p : ℝ) : ℝ :=
  ∑ j ∈ (range (N + 1)).filter (fun j => k ≤ j), bterm N p j

theorem bterm_nonneg (N : ℕ) {p : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) (j : ℕ) : 0 ≤ bterm N p j := by
  unfold bterm
  have hq : 0 ≤ 1 - p := by linarith
  positivity

theorem tail_zero (N : ℕ) (p : ℝ) : tail N 0 p = 1 := by
  unfold tail
  rw [filter_true_of_mem (fun j _ => Nat.zero_le j)]
  have h := (add_pow p (1 - p) N).symm
  rw [show p + (1 - p) = (1 : ℝ) by ring, one_pow] at h
  rw [← h]
  refine sum_congr rfl (fun j _ => ?_)
  unfold bterm
  ring

/-- Fewer successes required, more chance: `P_N(≥ k+1) ≤ P_N(≥ k)`. -/
theorem tail_succ_le (N k : ℕ) {p : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) :
    tail N (k + 1) p ≤ tail N k p := by
  unfold tail
  apply sum_le_sum_of_subset_of_nonneg
  · intro j hj
    simp only [mem_filter] at hj ⊢
    exact ⟨hj.1, by omega⟩
  · intro j _ _
    exact bterm_nonneg N hp0 hp1 j

/-- `P_{N+1}(≥ k+1)` written over `i = 0..N`, by Pascal's rule `C(N+1,i+1) = C(N,i) + C(N,i+1)`. -/
theorem tail_succ_succ_expand (N k : ℕ) (p : ℝ) :
    tail (N + 1) (k + 1) p = ∑ i ∈ range (N + 1),
      (if k ≤ i then ((N.choose i : ℝ) + (N.choose (i + 1) : ℝ)) * p ^ (i + 1) * (1 - p) ^ (N - i)
       else 0) := by
  unfold tail
  rw [sum_filter, sum_range_succ', ite_eq_right (show ¬(k + 1 ≤ 0) by omega), add_zero]
  refine sum_congr rfl (fun i _ => ?_)
  by_cases hki : k ≤ i
  · rw [ite_eq_left (show k + 1 ≤ i + 1 by omega), ite_eq_left hki]
    unfold bterm
    rw [Nat.choose_succ_succ, show N + 1 - (i + 1) = N - i by omega]
    push_cast
    ring
  · rw [ite_eq_right (show ¬(k + 1 ≤ i + 1) by omega), ite_eq_right hki]

theorem tail_expand (N k : ℕ) (p : ℝ) :
    tail N k p = ∑ i ∈ range (N + 1),
      (if k ≤ i then (N.choose i : ℝ) * p ^ i * (1 - p) ^ (N - i) else 0) := by
  unfold tail
  rw [sum_filter]
  rfl

theorem tail_succ_expand (N k : ℕ) (p : ℝ) :
    tail N (k + 1) p = ∑ i ∈ range N,
      (if k ≤ i then (N.choose (i + 1) : ℝ) * p ^ (i + 1) * (1 - p) ^ (N - (i + 1)) else 0) := by
  unfold tail
  rw [sum_filter, sum_range_succ', ite_eq_right (show ¬(k + 1 ≤ 0) by omega), add_zero]
  refine sum_congr rfl (fun i _ => ?_)
  by_cases hki : k ≤ i
  · rw [ite_eq_left (show k + 1 ≤ i + 1 by omega), ite_eq_left hki]
    rfl
  · rw [ite_eq_right (show ¬(k + 1 ≤ i + 1) by omega), ite_eq_right hki]

/-- **Conditioning on the last day.** `P_{N+1}(≥ k+1) = p·P_N(≥ k) + (1-p)·P_N(≥ k+1)`. -/
theorem tail_succ_succ (N k : ℕ) (p : ℝ) :
    tail (N + 1) (k + 1) p = p * tail N k p + (1 - p) * tail N (k + 1) p := by
  rw [tail_succ_succ_expand, tail_expand, tail_succ_expand, mul_sum, mul_sum]
  -- split C(N,i) + C(N,i+1) into two sums
  have hsplit : ∀ i ∈ range (N + 1),
      (if k ≤ i then ((N.choose i : ℝ) + (N.choose (i + 1) : ℝ)) * p ^ (i + 1) * (1 - p) ^ (N - i)
       else 0)
      = p * (if k ≤ i then (N.choose i : ℝ) * p ^ i * (1 - p) ^ (N - i) else 0)
        + (if k ≤ i then (N.choose (i + 1) : ℝ) * p ^ (i + 1) * (1 - p) ^ (N - i) else 0) := by
    intro i _
    split_ifs
    · ring
    · ring
  rw [sum_congr rfl hsplit, sum_add_distrib]
  congr 1
  -- the C(N,i+1) part: the last term (i = N) is 0, and for i < N, (1-p)^(N-i) = (1-p)·(1-p)^(N-(i+1))
  rw [sum_range_succ, Nat.choose_succ_self, Nat.cast_zero, zero_mul, zero_mul, ite_self, add_zero]
  refine sum_congr rfl (fun i hi => ?_)
  have hiN : i < N := mem_range.mp hi
  split_ifs
  · rw [show N - i = N - (i + 1) + 1 by omega]
    ring
  · ring

/-- **With more days the tail can only grow.** -/
theorem tail_le_succ (N k : ℕ) {p : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) :
    tail N k p ≤ tail (N + 1) k p := by
  cases k with
  | zero => rw [tail_zero, tail_zero]
  | succ k =>
    rw [tail_succ_succ]
    have hmono := tail_succ_le N k hp0 hp1
    nlinarith [hmono, hp0, hp1]

theorem tail_mono_N {N N' : ℕ} (h : N ≤ N') (k : ℕ) {p : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) :
    tail N k p ≤ tail N' k p := by
  induction h with
  | refl => exact le_rfl
  | step _ ih => exact le_trans ih (tail_le_succ _ k hp0 hp1)

/-- **A count that reaches a level with `N'` days also reaches it with fewer.** -/
theorem reaches_of_more_days {N N' : ℕ} (h : N ≤ N') {k : ℕ} {p α : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1)
    (hk : tail N' k p ≤ α) : tail N k p ≤ α :=
  le_trans (tail_mono_N h k hp0 hp1) hk

/-- The tail is 0 once more successes are required than there are days. -/
theorem tail_beyond (N : ℕ) (p : ℝ) : tail N (N + 1) p = 0 := by
  unfold tail
  rw [filter_false_of_mem (fun j hj => by simp at hj; omega), sum_empty]

/-- The tail never rises as more successes are required. -/
theorem tail_anti (N : ℕ) {p : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) {k k' : ℕ} (h : k ≤ k') :
    tail N k' p ≤ tail N k p := by
  induction h with
  | refl => exact le_rfl
  | step _ ih => exact le_trans (tail_succ_le N _ hp0 hp1) ih

/-- The smallest `K` whose tail is at most `α` (it exists for `α ≥ 0`: `K = N + 1` has tail 0). A
threshold of `N + 1` means the level cannot be reached with `N` days: the table's "impossible". -/
noncomputable def threshold (N : ℕ) (p α : ℝ) : ℕ :=
  sInf {k | tail N k p ≤ α}

/-- **The thresholds never rise when fewer days are scored**: with `N ≤ N'` days, the smallest count
that reaches a level `α ≥ 0` is at most what it is with `N'` days. -/
theorem threshold_mono {N N' : ℕ} (h : N ≤ N') {p α : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) (hα : 0 ≤ α) :
    threshold N p α ≤ threshold N' p α := by
  unfold threshold
  have hne : {k | tail N' k p ≤ α}.Nonempty := ⟨N' + 1, by simp [tail_beyond, hα]⟩
  exact Nat.sInf_le (reaches_of_more_days h hp0 hp1 (Nat.sInf_mem hne))

/-- **The table's "K ≥ x" reading**: a count reaches the level exactly when it is at least the
threshold. -/
theorem reaches_iff {N k : ℕ} {p α : ℝ} (hp0 : 0 ≤ p) (hp1 : p ≤ 1) (hα : 0 ≤ α) :
    tail N k p ≤ α ↔ threshold N p α ≤ k := by
  have hne : {j | tail N j p ≤ α}.Nonempty := ⟨N + 1, by simp [tail_beyond, hα]⟩
  constructor
  · intro h
    exact Nat.sInf_le h
  · intro h
    exact le_trans (tail_anti N hp0 hp1 h) (Nat.sInf_mem hne)

end CapsuleProofs
