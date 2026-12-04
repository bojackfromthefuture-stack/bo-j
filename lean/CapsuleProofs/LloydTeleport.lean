import CapsuleProofs.Quantum

/-!
# Post-selected teleportation: all outcomes kept versus one outcome kept

Lloyd's time loop (P-CTC) works by post-selected teleportation. A Bell pair is made on qubits
B and C in the past; C is available from then on. Later, a sender holding a message qubit S in
state ρ measures S and B in the Bell basis. If the outcome is the Bell state |Φ⁺⟩, C carries ρ,
with no correction needed, even though C existed before ρ was prepared.

This file proves both halves of that statement, for any message state ρ:

* `no_message_unconditioned`: under ordinary quantum mechanics, whatever operation the sender
  applies to S and B (any Kraus family with `∑ Kᵢ† Kᵢ = 1`, outcomes summed over), C's state is
  (Tr ρ / 2) · I: it carries nothing of the message. This is `no_signalling` applied here.
* `teleport_back`: keeping only the |Φ⁺⟩ outcome, C's (unnormalised) state is ρ / 4.
* `teleport_back_prob`: that outcome has probability Tr ρ / 4 = 1/4 for every message, so
  renormalising gives exactly ρ. The outcome alone tells nothing about the message.

What is proved: in this protocol, keeping every outcome leaves C independent of ρ, and keeping
only the |Φ⁺⟩ outcome leaves C in state ρ after renormalising, an outcome of probability 1/4.

Interpretation, not formalised here: under Lloyd's rule (P-CTC), nature is postulated to allow
only that outcome, which is how the rule would carry ρ "to the past". The proofs say nothing
about time, about other protocols, or about whether nature follows Lloyd's rule; that last
question is for experiment.
-/

namespace CapsuleProofs

open Matrix

/-- The past state of the message qubit S, the travel partner B and the loop qubit C:
`ρ` on S, and the Bell state |Φ⁺⟩⟨Φ⁺| on B and C. Index `((s, b), c)`. -/
noncomputable def sentState (ρ : Matrix (Fin 2) (Fin 2) ℂ) :
    Matrix ((Fin 2 × Fin 2) × Fin 2) ((Fin 2 × Fin 2) × Fin 2) ℂ :=
  fun p q => ρ p.1.1 q.1.1 * (if p.1.2 = p.2 ∧ q.1.2 = q.2 then 1 / 2 else 0)

/-- Without post-selection, no operation on S and B changes C: C's state is (Tr ρ / 2) · I. -/
theorem no_message_unconditioned {ι : Type*} [Fintype ι]
    (K : ι → Matrix (Fin 2 × Fin 2) (Fin 2 × Fin 2) ℂ) (hK : ∑ i, (K i)ᴴ * K i = 1)
    (ρ : Matrix (Fin 2) (Fin 2) ℂ) :
    ptraceA (∑ i, actA (K i) (sentState ρ)) = (Matrix.trace ρ / 2) • (1 : Matrix (Fin 2) (Fin 2) ℂ) := by
  rw [no_signalling K hK]
  ext c c'
  fin_cases c <;> fin_cases c' <;>
    simp [ptraceA, sentState, Matrix.trace_fin_two, Fintype.sum_prod_type, Fin.sum_univ_two] <;>
    ring

/-- Keeping only the |Φ⁺⟩ outcome of the Bell measurement on S and B, C's unnormalised state
is ρ / 4: the message arrives in the past. -/
theorem teleport_back (ρ : Matrix (Fin 2) (Fin 2) ℂ) :
    ptraceA (actA bell (sentState ρ)) = (1 / 4 : ℂ) • ρ := by
  ext c c'
  fin_cases c <;> fin_cases c' <;>
    simp [ptraceA, actA, bell, sentState, Fintype.sum_prod_type, Fin.sum_univ_two,
      Matrix.smul_apply, map_ofNat] <;>
    ring

/-- The |Φ⁺⟩ outcome has probability Tr ρ / 4 (= 1/4 for any message state): it carries no
information about the message, and renormalising the output of `teleport_back` gives ρ. -/
theorem teleport_back_prob (ρ : Matrix (Fin 2) (Fin 2) ℂ) :
    Matrix.trace (ptraceA (actA bell (sentState ρ))) = Matrix.trace ρ / 4 := by
  rw [teleport_back, Matrix.trace_smul, smul_eq_mul]
  ring

end CapsuleProofs
