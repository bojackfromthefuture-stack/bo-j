# Results

## Run 1: NIST Randomness Beacon 2.0, chain 2 (November 2026)

Scored with `database_inbox.py` under [CONVENTION_v1.txt](CONVENTION_v1.txt), 200 fresh control salts per run.
Pulses downloaded with `fetch_beacon.py`, with no gaps in either range.

| Batch | Pulse indices (UTC, approx.) | Bits | Match rate | z | Binomial p | Controls z | Control rank p | 95% limit on steered fraction |
|---|---|---|---|---|---|---|---|---|
| 1, exploratory | 2043550–2044989 (25–26 Nov) | 737,280 | 0.501145 | +1.97 | 0.025 | −0.02 ± 1.01 | 0.010 | < 4.2×10⁻³ |
| 2, replication | 2033470–2043549 (18–25 Nov) | 5,160,960 | 0.499859 | −0.64 | 0.74 | +0.11 ± 0.99 | 0.786 | < 7.2×10⁻⁴ |
| Combined | 11,520 pulses, 8 days | 5,898,240 | 0.500020 | +0.10 | 0.46 | — | — | < 7.2×10⁻⁴ |

**Decision rule for batch 2**, set after batch 1 and before batch 2 was downloaded: fresh z below 2 means batch 1
was noise; 3 or more means test another batch; about 5 means worth taking seriously.

**Reading.** Batch 2's z = −0.64 is below 2, so under the rule batch 1 was noise. Batch 1's estimate of the steered
fraction, (2.3 ± 1.2)×10⁻³, and batch 2's, (−0.3 ± 0.4)×10⁻³, differ by 2.1σ once both uncertainties are counted. If
batch 1's estimate were exact, batch 2 should have shown z ≈ +5.2; but that comparison ignores batch 1's own error, so
it overstates the disagreement. The combined z = +0.10 is consistent with no steering.

**Control rank p** is the fraction of the 200 fresh control salts scoring at least as high as the convention (floor
1/201 ≈ 0.005). The values in the table are from the original runs' console output, committed verbatim in
[logs/run1_console.txt](logs/run1_console.txt) (0.010 = 2/201, 0.786 = 158/201).
Because the salts are new every run, rank p varies between runs: the independent audit got 0.030 for batch 1 and
0.726 for batch 2. With 200 controls it is a coarse check; the binomial p is the primary statistic.

**Result.** Over 18–26 November 2026, a sender targeting convention v1 steered fewer than 7.2×10⁻⁴ of the NIST
beacon's output bits (95%, one-sided). This is the null result ordinary physics predicts.

**Caveat.** The convention's targets were fixed in code before any real data were read, but the convention was
first committed publicly in this repository afterwards, so run 1 is not formally pre-registered. Every later run is.
As of 29 Nov 2026 the beacon's newest pulse was 2044989 (26 Nov, 18:08 UTC).

## Run 2: CURBy-Q, Bell-test randomness (all rounds, November 2026)

Scored under [CONVENTION_v1.txt](CONVENTION_v1.txt) as fixed for this source by [CURBY_NOTE_v1.txt](CURBY_NOTE_v1.txt)
and [CURBY_NOTE_v1_A.txt](CURBY_NOTE_v1_A.txt), both committed before any CURBy output was scored. Downloaded
30 Nov 2026 with `fetch_curby.py`; the run's console output is in [logs/run2_curby_console.txt](logs/run2_curby_console.txt).

**Data.** Rounds 1–28,297, every round CURBy-Q completed up to 22 Aug 2025, when it went offline.

| Rounds | Count |
|---|---|
| With a randomness output (scored) | 28,026 |
| Ended in a certification error (no output) | 265 |
| Request and precommit only, no outcome (no output) | 5 |
| Round number with no pulses | 1 |
| Total | 28,297 |

Errors were rare early (roughly 0.2–0.3% of rounds through round ~10,000; CURBy's paper reports 0.27% of protocol runs
failing in its first 40 days) and clustered after round ~21,000, giving 0.94% overall. Rounds without an output can't carry a message and are excluded, as the note fixes.

**Short outputs (diagnostic of CURBY_NOTE_v1_A).** 107 outputs were stored as 63 bytes, none shorter. Restoring
dropped leading zero bytes predicts 28,026/256 = 109.5 ± 10.4, so the count fits that cause (0.2σ).

| Analysis | Bits | Match rate | z | Binomial p | Controls z | Control rank p | 95% limit on steered fraction |
|---|---|---|---|---|---|---|---|
| Primary: all 28,026 outputs | 14,349,312 | 0.500086 | +0.65 | 0.258 | −0.03 ± 0.94 | 0.229 | < 6.1×10⁻⁴ |
| Sensitivity: 27,919 full-length outputs only | 14,294,528 | 0.500087 | +0.65 | 0.257 | −0.00 ± 1.05 | 0.279 | < 6.1×10⁻⁴ |
| Secondary: pooled with NIST run 1 | 20,247,552 | 0.500067 | +0.60 | 0.27 | — | — | < 5.0×10⁻⁴ |

**Result.** Over CURBy-Q's whole archive, a sender targeting convention v1 steered fewer than 6.1×10⁻⁴ of the
output bits (95%, one-sided), which come from a loophole-free Bell test and are certified random against classical
side information; with NIST run 1 pooled, fewer than 5.0×10⁻⁴. Null, as ordinary physics
predicts. The two analyses agree, so restoring the 107 short outputs changed nothing. The pooled row was computed from
the two runs' published match counts (exact counts are fixed to within a few bits by the printed rates).

**Erratum to CURBY_NOTE_v1_A.txt.** Section 1 of the addendum says "about 200" rounds were downloaded before the
first short output. The log shows 261. The addendum's hash fixes its text, so the correction is recorded here; it
changes nothing in the rule or the analysis.

## Run 3: NIST chain 2 after the restart (December 2026)

**Fixed before download (2 Dec 2026).** The beacon stopped after pulse 2044989 (26 Nov) and resumed with pulse 2044990
on 1 Dec. Batch 3 is every chain-2 pulse from 2044990 to the newest pulse published when the download starts, scored
once under convention v1 with 200 fresh control salts. Every pulse counts whatever its `statusCode`: pulse 2044990
carries code 2, the beacon's flag for a gap before it, and status codes describe the chain's continuity, not the
randomness. (Added 2 Dec, before any batch 3 pulse was scored.) It is reported on its own and pooled with batches 1
and 2.

**Data.** The first download started on 2 Dec and fixed the range at 2044990–2047185 (1 Dec 14:24 UTC to 3 Dec, about
1.5 days). It was stopped after about 680 pulses and resumed with the same range; all 2,196 pulses arrived, with no
gaps. Console output: [logs/run3_nist_console.txt](logs/run3_nist_console.txt).

| Analysis | Bits | Match rate | z | Binomial p | Controls z | Control rank p | 95% limit on steered fraction |
|---|---|---|---|---|---|---|---|
| Batch 3 | 1,124,352 | 0.500629 | +1.33 | 0.091 | −0.00 ± 1.10 | 0.134 | < 2.8×10⁻³ |
| NIST batches 1–3 pooled | 7,022,592 | 0.500117 | +0.62 | 0.27 | — | — | < 8.6×10⁻⁴ |
| All data: NIST 1–3 and CURBy-Q | 21,371,904 | 0.500096 | +0.89 | 0.19 | — | — | < 5.5×10⁻⁴ |

**Result.** Null again. Batch 3 alone rules out a sender steering more than 2.8×10⁻³ of its bits; across all 21.4
million bits scored so far, fewer than 5.5×10⁻⁴ (95%, one-sided). Pooled limits can loosen as data are added when a
new batch's z is positive, as here: the NIST limit is now 8.6×10⁻⁴, against 7.2×10⁻⁴ for batches 1 and 2. That is
ordinary scatter, not a signal. Pooled rows were computed from the published match rates, which fix the match counts
to within a few bits. The control rank p of 0.134 is 27/201.

## Reproduce

```sh
python fetch_beacon.py --first 2043550 --last 2044989 --out batch1.jsonl
python fetch_beacon.py --first 2033470 --last 2043549 --out batch2.jsonl
python database_inbox.py file batch1.jsonl "NIST-beacon-2.0/chain2"
python database_inbox.py file batch2.jsonl "NIST-beacon-2.0/chain2"
```

The convention's z and match rate reproduce exactly. An independent audit (30 Nov 2026) re-downloaded all 11,520
pulses from the live beacon (no gaps, no duplicates) and matched batches 1, 2 and the combined set to every printed
digit; its control rank p values were 0.030, 0.726 and 0.438. The control values and rank p differ from run to run, because the salts are new each time.

Run 2 (the CURBy archive is fixed, so the outputs reproduce exactly):

```sh
python fetch_curby.py
python database_inbox.py file curbyq.jsonl CURBy-Q
python database_inbox.py file curbyq_64only.jsonl CURBy-Q
```
