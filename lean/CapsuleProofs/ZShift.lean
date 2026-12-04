import Mathlib

/-!
# How far a few forced bits move z

Convention v1 scores `M` matching bits out of `N` and reports `z = (M - N/2) / √(N/4)`.
If a sender forces `C` of the bits to match and the other `N - C` match half the time, the
expected count is `(N - C)/2 + C`, so the expected z is `C / √N` (`z_shift`).

For the 21,371,904 bits scored under v1, forcing 64 bits therefore moves z by about 0.014
(`z_shift_64`), far too little to see. This is the figure the capsule README gives (an earlier
draft said 0.002, which an audit corrected).
-/

namespace CapsuleProofs

/-- Expected z when `C` of `N` bits are forced and the rest are fair coins (`N > 0` in use; the
identity also holds formally for `N ≤ 0`, where Lean takes both sides as 0). -/
theorem z_shift (N C : ℝ) :
    ((N - C) / 2 + C - N / 2) / Real.sqrt (N / 4) = C / Real.sqrt N := by
  have h4 : Real.sqrt (N / 4) = Real.sqrt N / 2 := by
    rw [Real.sqrt_div' N (by norm_num : (0 : ℝ) ≤ 4),
      show (4 : ℝ) = 2 ^ 2 by norm_num, Real.sqrt_sq (by norm_num : (0 : ℝ) ≤ 2)]
  rw [h4, show (N - C) / 2 + C - N / 2 = C / 2 by ring]
  exact div_div_div_cancel_right₀ (by norm_num : (2 : ℝ) ≠ 0) C (Real.sqrt N)

/-- `√21371904` lies between 4622 and 4623. -/
theorem sqrt_bits_bounds :
    (4622 : ℝ) < Real.sqrt 21371904 ∧ Real.sqrt 21371904 < 4623 := by
  constructor
  · rw [Real.lt_sqrt (by norm_num)]
    norm_num
  · rw [Real.sqrt_lt' (by norm_num)]
    norm_num

/-- Forcing 64 of the 21,371,904 bits scored under v1 moves z by between 0.0138 and 0.0139. -/
theorem z_shift_64 :
    (138 / 10000 : ℝ) < 64 / Real.sqrt 21371904 ∧ 64 / Real.sqrt 21371904 < (139 / 10000 : ℝ) := by
  obtain ⟨hlo, hhi⟩ := sqrt_bits_bounds
  have hpos : (0 : ℝ) < Real.sqrt 21371904 := by linarith
  constructor
  · rw [lt_div_iff₀ hpos]
    linarith
  · rw [div_lt_iff₀ hpos]
    linarith

end CapsuleProofs
