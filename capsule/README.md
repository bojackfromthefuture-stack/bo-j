# Entanglement time capsule

A test of whether anyone in the future can steer quantum outcomes that have already been recorded. It asks this of
public archives of quantum randomness, using a convention published in advance. It is the experimental companion to
`chronopost.past`: that module simulates what a channel to the past would have to obey, and this folder looks for one.

## The commitment

[CONVENTION_v1.txt](CONVENTION_v1.txt) fixes the targets, the statistic, the controls and the thresholds. Its SHA-256 is

```
ebdf5676ec8fa1608fd134751bccb7b1b6f61fd5c23267c75f9ffb5a4ef2374d
```

Commit dates are set by whoever makes the commit, so they prove nothing on their own. The first timestamp GitHub itself
records for the convention is the merge of pull request #1, on 30 Nov 2026 at 09:39 PST (the file was first committed on
29 Nov). For CURBy, the same applies: `CURBY_NOTE_v1.txt` was merged in pull request #4 (30 Nov, 12:01 PST) and
`CURBY_NOTE_v1_A.txt` in pull request #5 (13:13 PST), each before the CURBy download it governs. An independent timestamp
service such as OpenTimestamps would give stronger evidence for future conventions. To check that the file is unchanged:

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

CURBy-Q's 512-bit outputs come from a loophole-free Bell test and are certified random against an adversary holding
classical side information (the CURBy paper's classical-proof extractor), not quantum side information. [CURBY_NOTE_v1.txt](CURBY_NOTE_v1.txt)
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
and fewer than 6.1×10⁻⁴ of CURBy-Q's 14.3 million Bell-test bits (5.0×10⁻⁴ pooled).

## Quantum-hardware experiments (`experiments/`)

These run on IBM's simulated Heron chip (FakeTorino) by default, and every number they print so far comes from that
simulation, not from real hardware. `run_plan_ibm.py --submit` sends the 10-qubit plan to a real IBM chip, which needs
an IBM Quantum account. Section numbers in the scripts refer to the unpublished study "A Hybrid Time-Loop Machine",
which is not in this repository.

| File | What it does |
|---|---|
| `lab_null_test.py` | A/B null test on teleportation: a flag tied to the Bell outcome (test) versus two independent quantum coins (control). The circuits contain no time loop; the test bounds ε, the size of a post-selection effect in one simple model we chose (presence × coupling), not every possible loop effect |
| `short_gap_capsule.py` | The same check with a short delay between the steps. It prints the A−B difference in P(00) and in the match rate, with their errors, not a bound on ε |
| `ten_qubit_loop_experiment.py`, `run_plan_ibm.py` | Return probability of a chaotic 4-qubit chain Bell-paired with 4 partners, which equals its spectral form factor \|Tr U\|²/d². It computes what a post-selected loop would give, using ordinary quantum mechanics; it cannot test whether nature post-selects |
| `capsule_theory_sim.py` | Lloyd's rule and ordinary quantum mechanics compared on the capsule protocol (Deutsch's rule is in `review_checks.py`) |
| `review_checks.py` | Independent checks: classical-copy equivalence, T1 memory error, exact binomial counts, Deutsch fixed point |

```sh
pip install numpy scipy qiskit qiskit-aer qiskit-ibm-runtime
```

Tested with Python 3.13, qiskit 2.6.2, qiskit-aer 0.18.4, qiskit-ibm-runtime 0.52.1, numpy 2.5.3 and scipy 1.18.1.

**ER = EPR and the wording rule.** In holographic models, entanglement is tied to spacetime geometry, and ER = EPR
conjectures that entangled systems are joined by Einstein–Rosen bridges
([Maldacena & Susskind 2013](https://arxiv.org/abs/1306.0533)). The tests here do not test ER = EPR: they test one
specific post-selection hypothesis. The 10-qubit circuit is not a wormhole experiment either. Unlike the 2022
traversable-wormhole experiment on Google's Sycamore processor ([Jafferis et al.](https://doi.org/10.1038/s41586-022-05424-3)),
whose interpretation was disputed ([Kobrin, Schuster & Yao](https://arxiv.org/abs/2302.07897)), it couples nothing
between the two halves and sends no message. Its results are to be described as a spectral form factor (return
probability), never as scrambling, teleportation or a wormhole. This rule was set on 30 Nov 2026 and corrected the
same day after review, before any hardware data existed.

## What a result would mean

A null result is expected, and it cannot tell "nature does not post-select" from "nobody chose to send". A positive
result would have to replicate on unseen pulses, on a second archive and in a blinded rerun, and a flaw in the
source or the analysis would be far likelier than new physics.
