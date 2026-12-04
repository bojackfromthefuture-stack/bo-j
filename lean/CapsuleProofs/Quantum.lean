import Mathlib

/-!
# Quantum-information facts behind the study

Finite-dimensional statements in plain matrices over `ℂ`. A two-part system has index type
`α × β` (A first, B second); a density matrix is a matrix indexed by it.

* `no_signalling`: any operation on A alone (Kraus operators `Kᵢ` with `∑ Kᵢ† Kᵢ = 1`) leaves
  B's reduced state unchanged. This is why entanglement alone cannot carry a message, and why
  a stored entangled qubit is no better than a recorded random bit.
* `measure_bell`: measuring A's half of the Bell pair (|00⟩ + |11⟩)/√2 in the computational basis
  leaves the classical mixture ½(|00⟩⟨00| + |11⟩⟨11|): B holds a classical copy of A's bit.
  `bell_B` and `copy_B`: B's reduced state is I/2 before and after.
* `lloyd_operator`, `lloyd_output`, `lloyd_paradox_excluded`: Lloyd's post-selected time loop
  (P-CTC) applied to the grandfather paradox. A chronology-respecting qubit (the "gun") flips
  the loop qubit when it is 1. Lloyd's rule sends ρ to C ρ C† (then normalises), with C the
  partial trace of the gate over the loop qubit. Here C = diag(2, 0), so the firing branch gets
  weight zero: a certain firing is excluded outright (output 0, nothing to normalise), and any
  input ends with the gun not firing.
* `sff_le_one`: the spectral form factor |Tr U|²/d² of any unitary U is at most 1.

These are mathematics: they say what follows from quantum mechanics and from Lloyd's rule,
not whether nature follows Lloyd's rule.
-/

namespace CapsuleProofs

open Matrix

section Bipartite

variable {α β ι : Type*} [Fintype α] [Fintype β] [Fintype ι]

/-- Partial trace over the first system A: `(Tr_A ρ) b b' = ∑ₐ ρ (a,b) (a,b')`. -/
noncomputable def ptraceA (ρ : Matrix (α × β) (α × β) ℂ) : Matrix β β ℂ :=
  fun b b' => ∑ a, ρ (a, b) (a, b')

/-- Partial trace over the second system B: `(Tr_B U) a a' = ∑ₜ U (a,t) (a',t)`. -/
noncomputable def ptraceB (U : Matrix (α × β) (α × β) ℂ) : Matrix α α ℂ :=
  fun a a' => ∑ t, U (a, t) (a', t)

/-- `(K ⊗ I) ρ (K ⊗ I)†`, written entrywise: an operator `K` acting on A only. -/
noncomputable def actA (K : Matrix α α ℂ) (ρ : Matrix (α × β) (α × β) ℂ) :
    Matrix (α × β) (α × β) ℂ :=
  fun p q => ∑ x, ∑ x', K p.1 x * ρ (x, p.2) (x', q.2) * star (K q.1 x')

/-- **No-signalling.** An operation on A alone, with Kraus operators `K i` satisfying
`∑ᵢ (K i)† (K i) = 1`, does not change B's reduced state. -/
theorem no_signalling [DecidableEq α] (K : ι → Matrix α α ℂ) (hK : ∑ i, (K i)ᴴ * K i = 1)
    (ρ : Matrix (α × β) (α × β) ℂ) :
    ptraceA (∑ i, actA (K i) ρ) = ptraceA ρ := by
  have hK' : ∀ x x' : α, ∑ i, ∑ a, star (K i a x') * K i a x = if x' = x then 1 else 0 := by
    intro x x'
    have h := congrFun (congrFun hK x') x
    simpa [Matrix.sum_apply, Matrix.mul_apply, Matrix.conjTranspose_apply, Matrix.one_apply]
      using h
  ext b b'
  simp only [ptraceA, actA, Matrix.sum_apply]
  calc ∑ a, ∑ i, ∑ x, ∑ x', K i a x * ρ (x, b) (x', b') * star (K i a x')
      = ∑ i, ∑ a, ∑ x, ∑ x', K i a x * ρ (x, b) (x', b') * star (K i a x') :=
        Finset.sum_comm
    _ = ∑ i, ∑ x, ∑ a, ∑ x', K i a x * ρ (x, b) (x', b') * star (K i a x') :=
        Finset.sum_congr rfl (fun _ _ => Finset.sum_comm)
    _ = ∑ i, ∑ x, ∑ x', ∑ a, K i a x * ρ (x, b) (x', b') * star (K i a x') :=
        Finset.sum_congr rfl (fun _ _ => Finset.sum_congr rfl (fun _ _ => Finset.sum_comm))
    _ = ∑ x, ∑ i, ∑ x', ∑ a, K i a x * ρ (x, b) (x', b') * star (K i a x') :=
        Finset.sum_comm
    _ = ∑ x, ∑ x', ∑ i, ∑ a, K i a x * ρ (x, b) (x', b') * star (K i a x') :=
        Finset.sum_congr rfl (fun _ _ => Finset.sum_comm)
    _ = ∑ x, ∑ x', ρ (x, b) (x', b') * ∑ i, ∑ a, star (K i a x') * K i a x := by
        refine Finset.sum_congr rfl (fun x _ => Finset.sum_congr rfl (fun x' _ => ?_))
        rw [Finset.mul_sum]
        refine Finset.sum_congr rfl (fun i _ => ?_)
        rw [Finset.mul_sum]
        refine Finset.sum_congr rfl (fun a _ => ?_)
        ring
    _ = ∑ x, ∑ x', ρ (x, b) (x', b') * (if x' = x then 1 else 0) := by
        simp only [hK']
    _ = ∑ a, ρ (a, b) (a, b') := by
        simp

end Bipartite

section Bell

/-- Projector onto `|a⟩` for a qubit. -/
noncomputable def proj (a : Fin 2) : Matrix (Fin 2) (Fin 2) ℂ :=
  fun x y => if x = a ∧ y = a then 1 else 0

/-- The Bell state |Φ⁺⟩⟨Φ⁺| with |Φ⁺⟩ = (|00⟩ + |11⟩)/√2: entries ½ on |aa⟩⟨a'a'|. -/
noncomputable def bell : Matrix (Fin 2 × Fin 2) (Fin 2 × Fin 2) ℂ :=
  fun p q => if p.1 = p.2 ∧ q.1 = q.2 then 1 / 2 else 0

/-- The classical copy ½(|00⟩⟨00| + |11⟩⟨11|): equal bits, no coherence. -/
noncomputable def copyState : Matrix (Fin 2 × Fin 2) (Fin 2 × Fin 2) ℂ :=
  fun p q => if p = q ∧ p.1 = p.2 then 1 / 2 else 0

/-- Measuring A's half of the Bell pair leaves B with a classical copy of A's bit. -/
theorem measure_bell : ∑ a, actA (proj a) bell = copyState := by
  ext ⟨a, b⟩ ⟨a', b'⟩
  fin_cases a <;> fin_cases b <;> fin_cases a' <;> fin_cases b' <;>
    simp [actA, proj, bell, copyState, Matrix.sum_apply, Fin.sum_univ_two] <;> norm_num

/-- B's reduced state of the Bell pair is I/2. -/
theorem bell_B : ptraceA bell = fun b b' => if b = b' then (1 / 2 : ℂ) else 0 := by
  ext b b'
  fin_cases b <;> fin_cases b' <;> simp [ptraceA, bell, Fin.sum_univ_two]

/-- B's reduced state after A is measured is still I/2 (no-signalling, in this example). -/
theorem copy_B : ptraceA copyState = fun b b' => if b = b' then (1 / 2 : ℂ) else 0 := by
  ext b b'
  fin_cases b <;> fin_cases b' <;> simp [ptraceA, copyState, Fin.sum_univ_two]

end Bell

section Lloyd

/-- The grandfather-paradox gate on (gun, loop qubit): if the gun qubit is 1, the loop qubit is
flipped; if it is 0, nothing happens. -/
noncomputable def gunGate : Matrix (Fin 2 × Fin 2) (Fin 2 × Fin 2) ℂ :=
  fun p q => if p.1 = q.1 then
      (if p.1 = 0 then (if p.2 = q.2 then 1 else 0) else (if p.2 = q.2 then 0 else 1))
    else 0

/-- diag(2, 0). -/
noncomputable def lloydC : Matrix (Fin 2) (Fin 2) ℂ :=
  fun a a' => if a = 0 ∧ a' = 0 then 2 else 0

/-- Lloyd's operator C = Tr_loop(gate) is diag(2, 0). -/
theorem lloyd_operator : ptraceB gunGate = lloydC := by
  ext a a'
  fin_cases a <;> fin_cases a' <;> simp [ptraceB, gunGate, lloydC, Fin.sum_univ_two] <;> norm_num

/-- Lloyd's rule sends any gun state ρ to C ρ C† = 4 ρ₀₀ |0⟩⟨0|: after normalising, the gun
never fires. -/
theorem lloyd_output (ρ : Matrix (Fin 2) (Fin 2) ℂ) :
    ptraceB gunGate * ρ * (ptraceB gunGate)ᴴ
      = fun a a' => if a = 0 ∧ a' = 0 then 4 * ρ 0 0 else 0 := by
  rw [lloyd_operator]
  ext a a'
  fin_cases a <;> fin_cases a' <;>
    simp [Matrix.mul_apply, Matrix.conjTranspose_apply, Fin.sum_univ_two, lloydC] <;>
    ring

/-- A gun certain to fire (ρ = |1⟩⟨1|) gets output 0 under Lloyd's rule: that history is
excluded, and there is nothing to normalise. -/
theorem lloyd_paradox_excluded :
    ptraceB gunGate * proj 1 * (ptraceB gunGate)ᴴ = 0 := by
  rw [lloyd_output]
  ext a a'
  fin_cases a <;> fin_cases a' <;> simp [proj]

end Lloyd

/-- The spectral form factor |Tr U|²/d² of a unitary U is at most 1. -/
theorem sff_le_one {n : Type*} [Fintype n] [DecidableEq n] (U : Matrix n n ℂ)
    (hU : U ∈ Matrix.unitaryGroup n ℂ) :
    ‖Matrix.trace U‖ ^ 2 / (Fintype.card n : ℝ) ^ 2 ≤ 1 := by
  have htr : ‖Matrix.trace U‖ ≤ (Fintype.card n : ℝ) := by
    calc ‖Matrix.trace U‖ = ‖∑ i, U i i‖ := rfl
      _ ≤ ∑ i, ‖U i i‖ := norm_sum_le _ _
      _ ≤ ∑ _i : n, (1 : ℝ) := Finset.sum_le_sum (fun i _ => entry_norm_bound_of_unitary hU i i)
      _ = Fintype.card n := by simp
  exact div_le_one_of_le₀ (pow_le_pow_left₀ (norm_nonneg _) htr 2) (by positivity)

end CapsuleProofs
