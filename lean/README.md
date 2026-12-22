# Machine-checked proofs (Lean 4 + Mathlib)

This folder holds formal proofs of mathematical statements the capsule relies on. Lean checks
that each proof follows from its assumptions. It says nothing about whether nature post-selects,
and it does not check data, the Python code, the hashing or the IBM code: those are checked by
running, testing and auditing.

Every pull request that touches `lean/`, and every push to the default branch that does, is checked on GitHub
by Lean's official action (`.github/workflows/lean.yml`). Three things fail the check:
1. any proof Lean does not accept (an error, which always fails the build);
2. the words `sorry`, `admit` or `native_decide`, or an `axiom` declaration, anywhere in our `.lean` files;
3. the axiom audit: a theorem in `CapsuleProofs` that rests on anything beyond Lean's standard three axioms
   (`propext`, `Classical.choice`, `Quot.sound`), which also catches `sorry` and `native_decide` behind the scenes.

Warnings do not fail the check. Lean prints one harmless suggestion per file (to adopt its newer "module" file
layout), so treating warnings as errors would fail every build without adding anything to correctness. The check
runs on GitHub's free runner for public repositories and uses no secrets.

## What is proved

| File | Theorem | Statement |
|---|---|---|
| `RankPValue.lean` | `rank_count_le`, `rank_pvalue_valid` | The control-salt rank p-value, (controls at or above the real score + 1) / (n + 1), is valid: if the real target is exchangeable with the controls, the chance it is at most k/(n+1) is at most k/(n+1), whatever the scores and ties. |
| `ZShift.lean` | `z_shift` | Forcing C of N bits (the rest fair) moves the expected z of convention v1 by exactly C/√N. |
| `ZShift.lean` | `z_shift_64` | For the 21,371,904 bits scored under v1, forcing 64 bits moves z by between 0.0138 and 0.0139. |
| `BinomialTail.lean` | `binom_tail_le` | For a binomial count, P(at least k successes) ≤ C(N,k) pᵏ. |
| `BinomialTail.lean` | `two_matches_bound`, `two_matches_three_sigma` | Run 4 (2,998 headers, p = 2⁻¹⁶): two exact matches would give p ≤ 1.0460×10⁻³, hence below 3σ (1.3499×10⁻³). |
| `BinomialTail.lean` | `four_matches_bound`, `four_matches_five_sigma` | Four exact matches would give p ≤ 1.8211×10⁻⁷, hence below 5σ (2.8665×10⁻⁷). |
| `Quantum.lean` | `no_signalling` | Any operation on system A alone (Kraus operators with ∑ Kᵢ†Kᵢ = 1) leaves B's reduced state unchanged: entanglement alone carries no message. |
| `Quantum.lean` | `measure_bell`, `bell_B`, `copy_B` | Measuring A's half of the Bell pair (\|00⟩ + \|11⟩)/√2 leaves the classical mixture ½(\|00⟩⟨00\| + \|11⟩⟨11\|): B holds a classical copy of A's bit, and B's own state is I/2 before and after. |
| `Quantum.lean` | `lloyd_operator`, `lloyd_output`, `lloyd_paradox_excluded` | Under Lloyd's post-selected time loop, a gun qubit that flips the loop qubit when it fires gets C = Tr_loop(gate) = diag(2, 0): every input ends with the gun not firing, and a certain firing has weight 0 (that history is excluded). |
| `Quantum.lean` | `sff_le_one` | The spectral form factor \|Tr U\|²/d² of any unitary U is at most 1. |
| `LloydTeleport.lean` | `no_message_unconditioned` | In post-selected teleportation (message qubit S in state ρ, Bell pair on B and C made in the past), any operation on S and B with all outcomes kept leaves C in (Tr ρ / 2)·I: no message. |
| `LloydTeleport.lean` | `teleport_back`, `teleport_back_prob` | Keeping only the \|Φ⁺⟩ outcome of the Bell measurement on S and B, C's state is ρ/4; that outcome has probability 1/4 for every message, so after renormalising C holds exactly ρ. (Interpretation, not formalised: Lloyd's rule postulates that only that outcome is allowed, which is how it would carry ρ to the past. The proofs say nothing about time, other protocols, or whether nature follows the rule.) |
| `BitcoinMedian.lean` | `mtp_le_succ`, `mtp_mono_prefix`, `mtp_monotone` | CONVENTION_v3's B2030: if every block's timestamp is greater than the median time of the 11 blocks before it (Bitcoin's consensus rule; the proof needs only "at least", one block at a time), the median time (Bitcoin Core's: the 11 timestamps sorted, the one at index 5) never decreases from block to block, so never along the chain, finite or not. Blocks 0 to 9, with shorter windows, are not modelled. |
| `BitcoinMedian.lean` | `first_block_well_defined` | So "the lowest-height block whose median time is at or after T" is well defined: once any block reaches T there is a lowest one, and exactly it and every later block are at or after T. |
| `ThresholdMono.lean` | `tail_succ_succ`, `tail_mono_N` | For K' ~ Binomial(N, p): P_{N+1}(K' ≥ k+1) = p·P_N(K' ≥ k) + (1-p)·P_N(K' ≥ k+1), hence P_N(K' ≥ k) ≤ P_{N'}(K' ≥ k) whenever N ≤ N'. |
| `ThresholdMono.lean` | `reaches_iff` | A count reaches a level exactly when it is at least that level's threshold (the table's "K ≥ x"); a threshold of N + 1 means "impossible". |
| `ThresholdMono.lean` | `reaches_of_more_days`, `threshold_mono` | CONVENTION_v3 section 6: a count that reaches the evidence or candidate level with N' scored days also reaches it with fewer, so the smallest such count (the table's thresholds) never rises when fewer days are scored, for any level α ≥ 0 and any p in [0, 1]. |

The 3σ and 5σ levels are the standard normal tail values, used as given constants. In `Quantum.lean`, operators
on one part of a two-part system are written entrywise (`actA K ρ` is (K ⊗ I) ρ (K ⊗ I)†), and the quantum results
are consequences of quantum mechanics and of Lloyd's rule, not tests of whether nature follows Lloyd's rule.

## Versions

Lean `v4.36.0` (`lean-toolchain`) and Mathlib `v4.36.0` (`lakefile.toml`).

## Building locally (optional)

Install Lean with [elan](https://github.com/leanprover/elan) (or the Lean 4 extension for VS Code), then:

```sh
cd lean
lake exe cache get   # downloads Mathlib already compiled
lake build
```
