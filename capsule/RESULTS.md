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
