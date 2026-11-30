# Entanglement time capsule

A test of whether anyone in the future can steer quantum outcomes that have already been recorded. It asks this of
public archives of quantum randomness, using a convention published in advance. It is the experimental companion to
`chronopost.past`: that module simulates what a channel to the past would have to obey, and this folder looks for one.

## The commitment

[CONVENTION_v1.txt](CONVENTION_v1.txt) fixes the targets, the statistic, the controls and the thresholds. Its SHA-256 is

```
ebdf5676ec8fa1608fd134751bccb7b1b6f61fd5c23267c75f9ffb5a4ef2374d
```

The commit that added it gives the public timestamp. To check that the file is unchanged:

```sh
sha256sum capsule/CONVENTION_v1.txt                          # Linux / macOS
Get-FileHash capsule\CONVENTION_v1.txt -Algorithm SHA256     # Windows PowerShell
```

`.gitattributes` keeps git from changing these files' line endings, which would change their hashes.

## Database receiver (runs today, no special hardware)

For every pulse of an archive, the convention derives 512 target bits from the pulse index. A future sender who can
enforce consistency on past quantum outcomes is invited to make the pulse's output match. Ordinary quantum mechanics
says each bit matches with probability exactly 1/2. Unpublished random control salts give the null distribution
for exactly the same data. Pulses recorded before publication count too, because a sender would act after reading the
convention.

Run these from the `capsule` folder:

```sh
pip install numpy scipy
python database_inbox.py simulate                                   # check the statistics on synthetic data
python fetch_beacon.py --days 1                                     # download NIST Beacon 2.0 pulses (resumable)
python database_inbox.py file nist_chain2.jsonl "NIST-beacon-2.0/chain2"
```

### Second source: CURBy-Q (Bell-test randomness)

CURBy-Q's 512-bit outputs are certified random by a loophole-free Bell test. [CURBY_NOTE_v1.txt](CURBY_NOTE_v1.txt)
(SHA-256 `5984a5a9df0b8a42628d159863fe385467c54c67bd72bfad882d82f9a025bef7`) pins down, before any CURBy output was downloaded, how the convention applies: the pulse index is
the CURBy-Q chain index of each `randomness` pulse, and the output is its 64-byte `randomness` field.
[CURBY_NOTE_v1_A.txt](CURBY_NOTE_v1_A.txt) (SHA-256 `7fd48bff207ef9edd17f41a5adf019b43240fd31cf996d305485bfc8d0c3df6e`), added during the download, restores leading zero
bytes that CURBy's storage drops from about 1 output in 256. The chain has
been offline since 22 Aug 2025, so its archive (rounds 1 to 28,297, so at most about 14.5 million bits) is fixed.

```sh
python fetch_curby.py                                  # all rounds from the Twine API (resumable, 4 parallel requests)
python database_inbox.py file curbyq.jsonl CURBy-Q
```

Results are in [RESULTS.md](RESULTS.md). Both runs are null: fewer than 7.2×10⁻⁴ of NIST's bits were steered over 8 days,
and fewer than 6.1×10⁻⁴ of CURBy-Q's 14.3 million Bell-certified bits (5.0×10⁻⁴ pooled).

## Quantum-hardware experiments (`experiments/`)

These run on IBM's simulated Heron chip (FakeTorino) by default, and every number they print so far comes from that
simulation, not from real hardware. `run_plan_ibm.py --submit` sends the 10-qubit plan to a real IBM chip, which needs
an IBM Quantum account. Section numbers in the scripts refer to the unpublished study "A Hybrid Time-Loop Machine",
which is not in this repository.

| File | What it does |
|---|---|
| `lab_null_test.py` | A/B null test on teleportation: a flag tied to the Bell outcome (test) versus two independent quantum coins (control), giving a bound on any loop effect ε |
| `short_gap_capsule.py` | The same check with a short delay between the steps (no loop, an ε bound only) |
| `ten_qubit_loop_experiment.py`, `run_plan_ibm.py` | 10-qubit circuit that scrambles information and measures how much comes back (spectral form factor) |
| `capsule_theory_sim.py` | Lloyd's rule and ordinary quantum mechanics compared on the capsule protocol (Deutsch's rule is in `review_checks.py`) |
| `review_checks.py` | Independent checks: classical-copy equivalence, T1 memory error, exact binomial counts, Deutsch fixed point |

```sh
pip install numpy scipy qiskit qiskit-aer qiskit-ibm-runtime
```

Tested with Python 3.13, qiskit 2.6.2, qiskit-aer 0.18.4, qiskit-ibm-runtime 0.52.1, numpy 2.5.3 and scipy 1.18.1.

**ER = EPR and the wording rule.** In holographic models, entanglement is tied to spacetime geometry, and ER = EPR
conjectures that entangled systems are joined by Einstein–Rosen bridges
([Maldacena & Susskind 2013](https://arxiv.org/abs/1306.0533)). Those bridges carry no signals, which is what the
null tests here check operationally. The 10-qubit circuit belongs to the same family as the 2022 traversable-wormhole
experiment on Google's Sycamore processor ([Jafferis et al.](https://doi.org/10.1038/s41586-022-05424-3)), whose
interpretation was disputed ([Kobrin, Schuster & Yao](https://arxiv.org/abs/2302.07897)). Its results are to be
described as a scrambling measurement, how much information comes back, never as creating or observing a wormhole.
This rule was set on 30 Nov 2026, before any hardware data existed.

## What a result would mean

A null result is expected, and it cannot tell "nature does not post-select" from "nobody chose to send". A positive
result would have to replicate on unseen pulses, on a second archive and in a blinded rerun, and a flaw in the
source or the analysis would be far likelier than new physics.
