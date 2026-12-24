# chronopost

Moving information through time, in both directions, as far as physics allows.

## To the future: real

`chronopost.future` uses **time-lock puzzles** (Rivest, Shamir and Wagner, 1996). A sealed
capsule can only be opened after `t` *sequential* modular squarings. That work can't be
spread across more machines, so `t` sets how far into the future the message arrives.
In pure RSW mode the sender knows the factors of `n`, so sealing takes no time at all. The
post-quantum hash chain (used by the default `hybrid` mode) has no such shortcut: sealing
costs the same total work spread over cores, about 2 hours on 4 cores for a 1-hour lock.

```sh
python -m chronopost calibrate                      # squarings/sec on this machine
python -m chronopost seal "hello, future" --seconds 3600 -o capsule.json   # hybrid: RSW + post-quantum hash chain
python -m chronopost open capsule.json              # hybrid: ~10 h with gmpy2, ~16 h without (~9 h without gmpy2 if you use --parallel)
                                                    # --mode rsw: ~1 h with gmpy2, ~8 h without
```

The capsule JSON can be published: it contains no shortcut to the key.
Format v3 offers `--mode rsw|hashchain|hybrid`: `hashchain` and the default `hybrid` resist
quantum computers (Shor breaks RSW, not sequential hashing). It authenticates every field, enforces 2048-bit moduli, pads the message length,
calibrates against GMP-speed attackers (install `gmpy2` to open ~3-6x faster, machine-dependent), and supports
`open --checkpoint` to resume. Read [SECURITY.md](SECURITY.md) for the threat model.

## To the past: simulated

No known physics sends information backwards in time. `chronopost.past` simulates what
such a channel would *have to obey* if closed timelike curves existed:

| Model | Rule | Grandfather paradox |
|---|---|---|
| **Novikov** | only self-consistent histories happen (`respond(m) == m`) | impossible: no history exists |
| **Deutsch (1991)** | the loop settles into a stationary distribution | resolves into a 50/50 mixture |

```sh
python -m chronopost past            # grandfather, bootstrap, prophecy, noisy-grandfather, factoring
```

`ctc_solve` shows time-loop computing: the future self sends back the input unchanged if
it solves the problem, and otherwise sends the next candidate. The only consistent
histories are the ones where the past self already holds the answer.

## To the past: tested

[`capsule/`](capsule/) looks for a real channel to the past. A published convention
([CONVENTION_v1.txt](capsule/CONVENTION_v1.txt), SHA-256 `ebdf5676…2374d`) invites any future sender able to
steer past quantum outcomes to bias public quantum-randomness archives such as the NIST beacon. There are also
small experiments for IBM quantum hardware; the first, a lab null test, ran on IBM's ibm_fez chip on 12 Dec 2026
(free Open Plan) and was null: no difference between the test and control arms (z = −0.61; ε < 1.5×10⁻² in the plan's
model). Results so far: three batches of NIST pulses
(about 9.5 days) and CURBy-Q's entire Bell-test archive (21.4 million bits in all), null, with fewer than 5.5×10⁻⁴ of
the bits steered ([RESULTS.md](capsule/RESULTS.md)). A second convention
([CONVENTION_v2.txt](capsule/CONVENTION_v2.txt), SHA-256 `7dd05fe9…6a5c`) asks instead for one 16-bit header a day, so
that a sender able to set only a few dozen bits in all could still be seen. Scored on 2,998 days of both archives, it is null too: no header matches its target. That folder needs `numpy` and `scipy` (plus `qiskit` for the
hardware experiments); chronopost itself still needs nothing beyond the standard library.

## Real physics

```sh
python -m chronopost physics    # antitelephone gps rocket wormhole dimensions cycle waves
                                # squeezing twotime sidis
```
Relativistic time dilation, the tachyonic antitelephone, a Morris-Thorne-Yurtsever wormhole
time machine, orbits in n dimensions, Kaluza-Klein towers, closed timelike curves with two
time dimensions, and the matter -> energy -> matter cycle (annihilation and Breit-Wheeler
pair creation, with exact four-momentum conservation), and waves (phase/group/front velocity
with a negative-group-velocity pulse, Fink time-reversal mirrors, Wheeler-Feynman advanced
waves, gravitational-wave chirps, squeezed light and EPR without signalling), two time
dimensions and time loops, and Sidis's entropy reversals tested against modern
thermodynamics. See [ANALYSIS.md](ANALYSIS.md).

## Machine-checked proofs

The [lean/](lean/) folder holds Lean 4 proofs of the statistics the capsule relies on: the control-salt
rank p-value is valid, forcing C of N bits moves z by C/√N, the convention v2 thresholds hold for
run 4's 2,998 headers, and the two claims convention v3 relies on: Bitcoin's median time never decreases (given its consensus rule
on timestamps), so B2030 is well defined, and the evidence and candidate thresholds never rise when fewer days are scored. It also
holds the quantum results described in [lean/README.md](lean/README.md). GitHub checks them on every pull request that touches that folder, with an
axiom audit that rejects any unfinished proof.

## Development

```sh
python -m pytest
```
No required dependencies beyond the Python 3.10+ standard library; `gmpy2` is optional. The capsule's tests need
numpy and scipy (and qiskit for the hardware runner's tests); without them they are skipped.

## Permanent copies

* **Zenodo:** release `v3-letter`, DOI [10.5281/zenodo.25185627](https://doi.org/10.5281/zenodo.25185627); every
  version, always the latest: [10.5281/zenodo.25185626](https://doi.org/10.5281/zenodo.25185626).
* **Raw CURBy-Q chain:** all 84,647 signed pulses and the chain record, as CURBy's API served them in December 2026,
  published on Zenodo on 24 December 2026: DOI [10.5281/zenodo.25575842](https://doi.org/10.5281/zenodo.25575842);
  every version: [10.5281/zenodo.25575841](https://doi.org/10.5281/zenodo.25575841).
* **Software Heritage:** [archived origin](https://archive.softwareheritage.org/browse/origin/?origin_url=https://github.com/bojackfromthefuture-stack/bo-j),
  saved on 13 December 2026 (branch `letter-v3` at `413a9d5`, the audited pull request), on 14 December 2026
  (the default branch and the tag `v3-letter` at `ee5548d`, the merge) and on 21 December 2026 (full visit at
  01:24:20 UTC, the default branch at `1fdaf9b`, holding the first copy of both archives).
* **Bitcoin timestamps:** OpenTimestamps proofs of the three conventions, the schedule, the CURBy-Q notes, the
  letter's manifest and the two NIST notes are in [capsule/timestamps/](capsule/timestamps/).
* **Copies of the archives for CONVENTION_v3:** the first copy of NIST's beacon and CURBy-Q, made on 20 December 2026
  and timestamped in Bitcoin blocks 980979 and 980983, is in [capsule/copies/](capsule/copies/README.md). Copies follow
  at least every three months until 31 December 2029.

## License

The code is under the [MIT license](LICENSE). The letter to the sender and its three drawings in
[capsule/letter/](capsule/letter/) are licensed separately under CC BY 4.0, as
[capsule/letter/LICENSE.txt](capsule/letter/LICENSE.txt) states.
