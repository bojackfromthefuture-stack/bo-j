import Mathlib

/-!
# Bitcoin's median time never decreases

CONVENTION_v3.txt defines B2030 as the lowest-height block whose *median time* is at or after
2030-01-01T00:00:00Z, the median time of a block being the median of the 11 header timestamps of
that block and the 10 blocks before it. It says that consensus makes the median time never
decrease along the chain, so that this block is well defined. This file proves that claim.

* `medianTime` is Bitcoin Core's `GetMedianTimePast` for 11 blocks: sort the 11 timestamps and take
  the one at index 11 / 2 = 5.
* Consensus requires every block's timestamp to be strictly greater than the median time of the 11
  blocks before it (Bitcoin Core, `ContextualCheckBlockHeader`: "time-too-old"). That rule is the
  hypothesis `rule`.
* `ts n` is the timestamp of the `n`-th block counted from any starting height, and `mtp ts n` is the
  median time of the block whose 11-block window starts at `n`.

`mtp_le_succ` proves that the median time never decreases from one block to the next, needing the
rule only for the next block (and only in its non-strict form); `mtp_mono_prefix` applies it to a
finite chain, block by block; `mtp_monotone` says it never decreases along the chain; and
`first_block_well_defined` that, once some block's median time is at or after a time `T`, there is a
lowest such block and exactly it and every block after it have a median time at or after `T`. (A
lowest qualifying block exists in any case, heights being natural numbers; what the monotonicity adds
is that the median time crosses `T` once and never goes back.)

Two modelling details. With `ts 0` the genesis block, `mtp ts n` is the median time of the block at
height `n + 10`, so the `b` of `first_block_well_defined` is B2030's height minus 10. The first ten
blocks of the chain (heights 0 to 9), whose median is taken over fewer than 11 timestamps, are not
modelled; their timestamps are from January 2009, so none of them can be B2030.

Nothing here models block hashes, work or reorganisations: the statement is about any sequence of
timestamps that obeys the rule, which every valid chain does.
-/

namespace CapsuleProofs

/-- The `k` timestamps of blocks `n, n+1, …, n+k-1`, oldest first. -/
def window (ts : ℕ → ℕ) (n : ℕ) : ℕ → List ℕ
  | 0 => []
  | k + 1 => ts n :: window ts (n + 1) k

theorem window_length (ts : ℕ → ℕ) (n k : ℕ) : (window ts n k).length = k := by
  induction k generalizing n with
  | zero => rfl
  | succ k ih => simp [window, ih]

theorem window_succ (ts : ℕ → ℕ) (n k : ℕ) :
    window ts n (k + 1) = window ts n k ++ [ts (n + k)] := by
  induction k generalizing n with
  | zero => simp [window]
  | succ k ih =>
    rw [window, ih (n + 1), window, List.cons_append, show n + 1 + k = n + (k + 1) by omega]

/-- Bitcoin Core's median time of 11 timestamps: sorted, the element at index `11 / 2 = 5`. -/
def medianTime (l : List ℕ) : ℕ :=
  (l.insertionSort (· ≤ ·)).getD (l.length / 2) 0

/-- The median time of the block whose window of 11 starts at block `n` (that is, block `n + 10`). -/
def mtp (ts : ℕ → ℕ) (n : ℕ) : ℕ :=
  medianTime (window ts n 11)

/-- In a list sorted in increasing order, `x` is at most the element at index `i` exactly when at
least `length - i` elements are at least `x`. -/
theorem le_getD_iff_count {u : List ℕ} (hu : u.Pairwise (· ≤ ·)) {i : ℕ} (hi : i < u.length)
    (x : ℕ) : x ≤ u.getD i 0 ↔ u.length - i ≤ u.countP (fun y => decide (x ≤ y)) := by
  induction u generalizing i with
  | nil => simp at hi
  | cons a v ih =>
    rw [List.pairwise_cons] at hu
    obtain ⟨ha, hv⟩ := hu
    have hle : v.countP (fun y => decide (x ≤ y)) ≤ v.length := List.countP_le_length
    have hcons : (a :: v).countP (fun y => decide (x ≤ y))
        = v.countP (fun y => decide (x ≤ y)) + (if x ≤ a then 1 else 0) := by
      rw [List.countP_cons]
      simp
    rw [hcons, List.length_cons]
    by_cases hxa : x ≤ a
    · -- every element is at least a, hence at least x: both sides hold
      have hall : v.countP (fun y => decide (x ≤ y)) = v.length := by
        rw [List.countP_eq_length]
        intro b hb
        exact decide_eq_true (le_trans hxa (ha b hb))
      rw [ite_eq_left hxa, hall]
      constructor
      · intro _
        omega
      · intro _
        cases i with
        | zero => simpa using hxa
        | succ j =>
          have hj : j < v.length := by simpa using hi
          rw [List.getD_cons_succ, List.getD_eq_getElem _ _ hj]
          exact le_trans hxa (ha _ (List.getElem_mem hj))
    · rw [ite_eq_right hxa, add_zero]
      cases i with
      | zero =>
        rw [List.getD_cons_zero]
        constructor
        · intro h
          exact absurd h hxa
        · intro h
          omega
      | succ j =>
        have hj : j < v.length := by simpa using hi
        rw [List.getD_cons_succ, ih hv hj]
        constructor <;> intro h <;> omega

/-- For 11 timestamps, `x` is at most their median time exactly when at least 6 of them are at
least `x`. -/
theorem le_medianTime_iff {l : List ℕ} (hl : l.length = 11) (x : ℕ) :
    x ≤ medianTime l ↔ 6 ≤ l.countP (fun y => decide (x ≤ y)) := by
  have hperm : List.Perm (l.insertionSort (· ≤ ·)) l := List.perm_insertionSort _ _
  have hsorted : (l.insertionSort (· ≤ ·)).Pairwise (· ≤ ·) := List.pairwise_insertionSort _ _
  have hlen : (l.insertionSort (· ≤ ·)).length = 11 := by rw [hperm.length_eq, hl]
  have hi : 11 / 2 < (l.insertionSort (· ≤ ·)).length := by rw [hlen]; norm_num
  unfold medianTime
  rw [hl, le_getD_iff_count (i := 11 / 2) hsorted hi x, hlen, hperm.countP_eq _]

/-- **The median time never decreases from one block to the next**, given the consensus rule that
each block's timestamp is greater than the median time of the 11 blocks before it. -/
theorem mtp_le_succ (ts : ℕ → ℕ) (n : ℕ) (rule_n : mtp ts n ≤ ts (n + 11)) :
    mtp ts n ≤ mtp ts (n + 1) := by
  have h6 : 6 ≤ (window ts n 11).countP (fun y => decide (mtp ts n ≤ y)) :=
    (le_medianTime_iff (window_length ts n 11) (mtp ts n)).mp le_rfl
  have hold : (window ts n 11).countP (fun y => decide (mtp ts n ≤ y))
      ≤ (window ts (n + 1) 10).countP (fun y => decide (mtp ts n ≤ y)) + 1 := by
    rw [show window ts n 11 = ts n :: window ts (n + 1) 10 from rfl, List.countP_cons]
    split <;> omega
  have ht : mtp ts n ≤ ts (n + 1 + 10) := by
    rw [show n + 1 + 10 = n + 11 by omega]
    exact rule_n
  have hnew : (window ts (n + 1) 11).countP (fun y => decide (mtp ts n ≤ y))
      = (window ts (n + 1) 10).countP (fun y => decide (mtp ts n ≤ y)) + 1 := by
    rw [show window ts (n + 1) 11 = window ts (n + 1) 10 ++ [ts (n + 1 + 10)]
      from window_succ ts (n + 1) 10, List.countP_append]
    simp [ht]
  exact (le_medianTime_iff (window_length ts (n + 1) 11) (mtp ts n)).mpr (by omega)

/-- **The median time never decreases along the chain.** -/
theorem mtp_monotone (ts : ℕ → ℕ) (rule : ∀ n, mtp ts n < ts (n + 11)) : Monotone (mtp ts) :=
  monotone_nat_of_le_succ (fun n => mtp_le_succ ts n (le_of_lt (rule n)))

/-- **The same for a finite chain.** If the rule holds for every block up to the window starting at
`L` (the blocks a real chain has), the median time never decreases over those windows. -/
theorem mtp_mono_prefix (ts : ℕ → ℕ) (L : ℕ) (rule : ∀ n, n < L → mtp ts n < ts (n + 11))
    {a b : ℕ} (hab : a ≤ b) (hb : b ≤ L) : mtp ts a ≤ mtp ts b := by
  revert hb
  induction hab with
  | refl => intro _; exact le_rfl
  | @step m _ ih =>
    intro hb
    exact le_trans (ih (by omega)) (mtp_le_succ ts m (le_of_lt (rule m (by omega))))

/-- **"The lowest-height block whose median time is at or after T" is well defined.** If any block
has a median time at or after `T`, there is a lowest one, `b`, and a block has a median time at or
after `T` exactly when it is `b` or comes after it. -/
theorem first_block_well_defined (ts : ℕ → ℕ) (rule : ∀ n, mtp ts n < ts (n + 11)) (T : ℕ)
    (h : ∃ n, T ≤ mtp ts n) : ∃ b, ∀ n, T ≤ mtp ts n ↔ b ≤ n := by
  classical
  refine ⟨Nat.find h, fun n => ⟨fun hn => Nat.find_min' h hn, fun hbn => ?_⟩⟩
  exact le_trans (Nat.find_spec h) (mtp_monotone ts rule hbn)

end CapsuleProofs
