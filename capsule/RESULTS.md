# Results

## Run 1: NIST Randomness Beacon 2.0, chain 2 (November 2026)

Scored with `database_inbox.py` under [CONVENTION_v1.txt](CONVENTION_v1.txt), 200 fresh control salts per run.
Pulses downloaded with `fetch_beacon.py`, with no gaps in either range.

| Batch | Pulse indices (UTC, approx.) | Bits | Match rate | z | Binomial p | Controls z | 95% limit on steered fraction |
|---|---|---|---|---|---|---|---|
| 1, exploratory | 2043550–2044989 (25–26 Nov) | 737,280 | 0.501145 | +1.97 | 0.025 | −0.02 ± 1.01 | < 4.2×10⁻³ |
| 2, replication | 2033470–2043549 (18–25 Nov) | 5,160,960 | 0.499859 | −0.64 | 0.74 | +0.11 ± 0.99 | < 7.2×10⁻⁴ |
| Combined | 11,520 pulses, 8 days | 5,898,240 | 0.500020 | +0.10 | 0.46 | — | < 7.2×10⁻⁴ |

**Decision rule for batch 2**, set after batch 1 and before batch 2 was downloaded: fresh z below 2 means batch 1
was noise; 3 or more means test another batch; about 5 means worth taking seriously.

**Reading.** Batch 1's z = +1.97 would mean a sender steering about 2.3×10⁻³ of the bits. At that rate batch 2
should have shown z ≈ +5.2. It showed −0.64, 5.9σ below that prediction, so batch 1 was a fluctuation.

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

The convention's z and match rate reproduce exactly. The control values differ slightly from run to run, because the
salts are new each time.
