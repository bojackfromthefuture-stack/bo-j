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

**Data.** Rounds 1–28,297 (round 0 was missed; see [CURBY_NOTE_v1_B.txt](CURBY_NOTE_v1_B.txt)), up to 22 Aug 2025, when it went offline.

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

## Run 4: daily 16-bit headers, convention v2 (December 2026)

**Fixed before scoring.** [CONVENTION_v2.txt](CONVENTION_v2.txt) (SHA-256 `7dd05fe9…6a5c`) was merged on GitHub at
12:54 UTC on 3 Dec 2026 (pull request #13). The NIST daily download and the single scoring run were made afterwards,
about 14:20 UTC the same day. The CURBy-Q headers come from the run 2 file (`curbyq.jsonl`), which was not changed.

**Data.** NIST Beacon 2.0: one lookup at 00:00 UTC for each of the 3,055 days from 23 Jul 2018 to 2 Dec 2026, none
failed. 2,717 days have a header; on 338 the beacon had no pulse that day (the chain 1 to chain 2 gap of Apr–Sep 2022,
the 2018–19 and Oct–Nov 2025 shutdowns, shorter outages), the same counts an independent audit found. CURBy-Q: 281 days
with a randomness pulse, also as the audit found. Console output: [logs/run4_v2_console.txt](logs/run4_v2_console.txt).

| Source | Headers (days) | Exact matches K | Chance expects | Exact p | Header-bit z | 95% limit on steered header bits |
|---|---|---|---|---|---|---|
| NIST Beacon 2.0 | 2,717 | 0 | 0.041 | 1 | −0.33 | < 7.9×10⁻³ (343 of 43,472 bits) |
| CURBy-Q | 281 | 0 | 0.004 | 1 | −0.45 | < 2.5×10⁻² (110 of 4,496 bits) |
| Both | 2,998 | 0 | 0.046 | 1 | −0.45 | < 7.5×10⁻³ (360 of 47,968 bits) |

200 fresh control salts gave a mean K of 0.050 (chance: 0.046) and header-bit z of +0.04 ± 0.98, so the test behaves
as it should on these data; 68% of controls scored a z at least as high as the real one.

**Result.** Null. No header in 2,998 days equals its target. A sender who set headers outright on some days would
have produced at least that many exact matches, so none was set in any day scored. A sender who succeeds only on some
attempts is limited to less than 1.0×10⁻³ of days (fewer than 3 expected headers, 95%, one-sided), and a sender setting
only some bits of the headers to fewer than 7.5×10⁻³ of them. Limits are one-sided: (max(z,0)+1.645)/√(header bits)
and −ln(0.05)/N for the share of days.

## Hardware window 1: lab null test on IBM ibm_fez (12 Dec 2026)

**Fixed before any hardware data.** [HARDWARE_PLAN_v3.txt](HARDWARE_PLAN_v3.txt) (SHA-256 `6b96ddb0…e705`) with
addenda [A](HARDWARE_PLAN_v3_A.txt) and [B](HARDWARE_PLAN_v3_B.txt), all merged by 4 Dec 2026; the runner as merged in
pull request #23 (`e30b404`), which passed an independent pre-run review. Both jobs ran on the free Open Plan instance
(IBM reported plan "open", pricing "free") and each was sent only after a typed YES.

**Cost check** (job `dcesdj5orb1c738ubb90`, 22:12 UTC): 2 × 2,000 shots of the null-test circuits, 3.0 s of chip time,
so 0.750 ms per shot including the job's fixed overhead. With the plan's ×1.5 safety factor this sized the null test
at 130,000 shots per arm (projected 292 s, under the 300 s ceiling; 140,000 would have projected 315 s).

**Null test** (job `dcesj1torb1c738ubjkg`, sent 22:24 UTC): 26 alternating pubs of 10,000 shots (A, B, A, B, …), all on
physical qubits 0–6 with 2 two-qubit gates in each arm, all 26 returned and readable; 71.0 s of chip time (0.273 ms per
shot). Files: [ledger](logs/hardware/ledger.jsonl), [cost](logs/hardware/cost.json),
[counts per pub](logs/hardware/null_ibm_fez_20261212T222531Z.json), [console](logs/hardware/window1_console.txt). The
raw result objects (`.pkl`) are kept offline by the person who ran the jobs.

| Arm | Shots | P(00) | Bob's record matches the description |
|---|---|---|---|
| A (flag tied to the Bell outcome) | 130,000 | 0.25686 | 0.4976 |
| B (flag tied to two fresh coins) | 130,000 | 0.25790 | 0.4989 |

**Result.** Null. Delta = P_A(00) − P_B(00) = −0.00104 ± 0.00171 (z = −0.61, two-sided p = 0.54). In the plan's
presence × coupling model the 95% one-sided upper limit is ε < 1.5×10⁻². This bounds that one model only; the circuits
contain no time loop. P(00) sits near 0.257 rather than 0.25 in both arms, from ordinary readout error, which cancels
in Delta.

**Checks recomputed independently from the counts:** every number above reproduces from the per-pub counts. The flag
agrees with its arm's condition in 99.55% (A) and 99.56% (B) of shots, so the mid-circuit conditional ran as written in
both arms. P(00) varies across pubs no more than chance allows (χ² = 3.0 and 9.6 on 12 degrees of freedom, p = 1.00
and 0.66), so there is no sign of drift during the job. The ledger, cost file and data file name the same jobs.

**Next.** Window 2 (short-gap test, part 1) is allowed by the runner from 28 days after the null test was sent,
9 Jan 2027 22:24:06 UTC, and only once IBM's 28-day usage figure shows no more than 30 s. IBM counts whole UTC days, so
its window still holds window 1's use on 9 Jan; in practice the test runs from 10 Jan 2027, after `check` (from
00:30 UTC) shows 30 s or less.

## Forward batches: clarification fixed before any is scored (4 Dec 2026)

[SCHEDULE_v2.txt](SCHEDULE_v2.txt), section 5, says that with about 90 days in a batch one exact match gives
"p = 1.3e-3 to 1.4e-3 (about 3 sigma)". That wording is loose, and it is superseded here, before batch F1 (or any
other forward batch) has been downloaded or scored. The thresholds are those of
[CONVENTION_v2.txt](CONVENTION_v2.txt), section 6, applied to the exact binomial p for N, the number of days in the
batch that have a header (outage days do not count): p ≤ 1.35×10⁻³ is evidence, p ≤ 2.87×10⁻⁷ a candidate. So one
exact match counts as 3σ evidence only if N ≤ 88 (p = 1.342×10⁻³ at 88 days, 1.357×10⁻³ at 89, 1.403×10⁻³ at 92);
in a batch with more header days, one match is reported as null, with its p. Two matches give p ≤ 9.8×10⁻⁷ and three
p ≤ 4.5×10⁻¹⁰ for any batch up to 92 days. The scorer already applies exactly these thresholds. Nothing else in the
schedule changes. (Point raised by the independent audit of 4 Dec 2026.)

## Forward batches: void batches, fixed before any is scored (4 Dec 2026)

SCHEDULE_v2.txt (section 5b) pools every scored forward batch with run 4 and does not foresee a batch that cannot be
scored. This note, written before any forward batch has been downloaded or scored, settles it. A batch is **void** only
if it was claimed but produced no result: no result recorded on its branch `results/<batch>` and none reported by the
workflow (for example, the run failed after the claim and before scoring finished). A void batch is recorded in
v2_scored.json and in this file, with its reason, through a reviewed pull request; it is never scored and contributes
nothing to any pooled result, and the next batch goes ahead. A batch that produced a result, whatever it is, is never
voided: its result stands and is pooled. The command that records a void batch refuses if GitHub shows a result for it.
(Point raised by the independent audit of 4 Dec 2026.)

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

Hardware window 1, from the saved counts (from `experiments/`):

```sh
python run_hardware.py analyse ../logs/hardware/null_ibm_fez_20261212T222531Z.json
```

Run 2 (the CURBy archive is fixed, so the outputs reproduce exactly):

```sh
python fetch_curby.py --first 1        # run 2 began at round 1; see CURBY_NOTE_v1_B.txt
python database_inbox.py file curbyq.jsonl CURBy-Q
python database_inbox.py file curbyq_64only.jsonl CURBy-Q
```

Run 3 (the range is fixed, so the outputs reproduce exactly):

```sh
python fetch_beacon.py --first 2044990 --last 2047185 --out batch3.jsonl
python database_inbox.py file batch3.jsonl "NIST-beacon-2.0/chain2"
```

Run 4 (past days do not change; the CURBy-Q file is run 2's):

```sh
python fetch_daily_nist.py --last 2026-12-02
python header_inbox.py score nist_daily.jsonl curbyq.jsonl
```
