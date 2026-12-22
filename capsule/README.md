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
classical side information, not quantum side information. The limit comes from how CURBy bounds the entropy of its raw
Bell data (probability estimation, which assumes classical side information); the paper also sets its extractor's
parameters for that case. [CURBY_NOTE_v1.txt](CURBY_NOTE_v1.txt)
(SHA-256 `5984a5a9df0b8a42628d159863fe385467c54c67bd72bfad882d82f9a025bef7`) pins down, before any CURBy output was downloaded, how the convention applies: the pulse index is
the CURBy-Q chain index of each `randomness` pulse, and the output is its 64-byte `randomness` field.
[CURBY_NOTE_v1_A.txt](CURBY_NOTE_v1_A.txt) (SHA-256 `7fd48bff207ef9edd17f41a5adf019b43240fd31cf996d305485bfc8d0c3df6e`), added during the download, restores leading zero
bytes that CURBy's storage drops from about 1 output in 256. The chain has
been offline since 22 Aug 2025, so its archive (rounds 1 to 28,297, so at most about 14.5 million bits) is fixed.

```sh
python fetch_curby.py                                  # all rounds from the Twine API (resumable, 4 parallel requests)
python database_inbox.py file curbyq.jsonl CURBy-Q
```

### Convention v2: one 16-bit header a day

v1 spreads a sender's signal over every bit, so a sender able to set a few dozen bits would be invisible: with 21 million
bits scored, forcing 64 of them adds about 32 matches above chance and moves z by about 0.014.
[CONVENTION_v2.txt](CONVENTION_v2.txt) asks instead for 16 named bits a day (the start of the first pulse of each UTC day,
in each archive) and counts headers set exactly. Its SHA-256 is
`7dd05fe9172756a8402210229c3d06163b03667046eaeded0135da5fb78b6a5c`. By chance a header matches 1 time in 65,536.

Of the 3,055 calendar days from 23 Jul 2018 to 2 Dec 2026, the NIST beacon published a pulse on 2,717. The other 338
fall in outages, mainly the gap between chain 1 and chain 2 (29 Apr to 21 Sep 2022), the 2018–19 and Oct–Nov 2025 US
government shutdowns, and some shorter stops; days with no pulse have no header. CURBy-Q's archive (26 Oct 2023 to
22 Aug 2025, with long gaps) has rounds on 281 days. Run 4 and an independent audit's download found the same counts.
Over these 2,998 days, 0.046 chance matches are expected: two exact matches give p = 1.0×10⁻³
(3σ evidence) and four give p = 1.8×10⁻⁷ (a 5σ candidate). The convention fixes p, not the number of matches. A candidate
must replicate on later days; partial fills are scored as a secondary bit count. v1 stays in force beside it.

v2 was merged on 3 Dec 2026 and scored once the same day (run 4 in [RESULTS.md](RESULTS.md)): no exact match in 2,998
headers, against 0.046 expected by chance. To reproduce:

```sh
python header_inbox.py simulate                               # check the statistics (0, 2 and 4 headers set)
python fetch_daily_nist.py --last 2026-12-02                  # one pulse per UTC day since 2018-07-23 (~3,000 requests, resumable)
python header_inbox.py score nist_daily.jsonl curbyq.jsonl    # curbyq.jsonl is run 2's file
```

### Convention v3 and the letter to the sender

v1 and v2 can show that someone steered the data, but not when the sender lived: their targets are already public.
[CONVENTION_v3.txt](CONVENTION_v3.txt) keys the daily target to two values that first become public around the start
of 2030: the first Bitcoin block whose median time is at or after 1 January 2030, as the chain stood at 23:00 UTC that
day, and drand quicknet round 66913012, published an hour later. Nobody can know the key before drand's value appears, and
since that value cannot be biased and comes after the block is fixed, no miner can aim at a key. Only headers
in this project's own copies of the archives count: listed in `copies/INDEX.txt` and saved to Software Heritage with
completed Bitcoin timestamps by 21:00 UTC on 31 December 2029, each proving it holds the day's first pulse. So matches in them would show knowledge of a key that
did not yet exist. The rule is set out for the sender in [letter/LETTER.md](letter/LETTER.md), with three drawings by
fehl0m (CC BY 4.0, [letter/LICENSE.txt](letter/LICENSE.txt)). `letter/MANIFEST.txt` lists the SHA-256 of each file;
its own SHA-256, `LETTER = 367918c233d67de3951bb4861a9e0a0e888cab486b46b1fab6e17699e1b199cf`, enters every target. CONVENTION_v3.txt's SHA-256 is
`edce98e886b1cff73eb38466cd9ba5bf5be1c503ba15f511ee0de636ffda4c66`. Nothing is scored under v3 before 2030. `python -m pytest -q test_letter.py` checks
the fingerprints, the worked examples and threshold table in v3, the key moment and the drawings' bytes; `sha256sum -c
MANIFEST.txt` in `letter/` checks the files.

#### Copying CURBy-Q for v3 (`copy_curbyq.py`)

v3 counts a CURBy-Q header only if the project's copy proves, offline, that it is the day's first randomness pulse
(section 5). [twine_verify.py](twine_verify.py) checks a Twine pulse with the standard library alone: its CID is
recomputed from the DAG-CBOR encoding of the whole pulse (sha3-512), and its RS256 signature is checked against the
key in the CURBy-Q chain record. [copy_curbyq.py](copy_curbyq.py) builds the copy:

```
python copy_curbyq.py fetch                          # every pulse, raw, into curbyq_raw/ (about 300 MB)
python copy_curbyq.py runs                           # verify the whole chain, write curbyq_runs.json
python copy_curbyq.py verify curbyq_runs.json --compare curbyq.jsonl   # offline check, and against run 2's headers
```

`fetch` can be stopped with Ctrl-C and run again; it goes on where it stopped. It stops by itself after 20 failed
rounds in a row, waits as the API asks (`Retry-After`), asks again for rounds that came back empty, and fills any
missing pulse one by one. It ends with an error unless every pulse up to the end of the chain is saved; that end is
taken from the API's latest round and never lowered by a later answer (`curbyq_raw/latest.json`).
`runs` checks every pulse's CID and signature, that indices run 0, 1, 2, ... with no gap, and that each pulse's
`links[0]` is the CID of the pulse before. It then keeps, for each day with a header, the run from the last pulse
dated before the day to the day's first randomness pulse, plus that round's signed request pulse (its `nBitsOut`
decides whether a dropped leading zero byte is restored, as CURBY_NOTE_v1_A.txt says). That each round number has
one request pulse is checked by `runs` over the whole chain; `verify` sees only the runs file, so it also requires
the request to be the run's own pulse whenever the run holds it. When the request lies before the run (a round
that began the day before), the entry's `lead` holds the pulses between them, linked, so `verify` can check that no
other request of that round number lies in between. `--compare` expects one difference, recorded in
CURBY_NOTE_v1_B.txt: run 2 started at round 1, so its 2023-10-26 header is index 5, where the day's first randomness
pulse is index 2; any other difference stops it. `curbyq_raw/` is not committed;
keep it, as it may be the only full copy of the chain outside CURBy's servers. `python -m pytest -q test_curbyq_copy.py`
tests both tools on 11 real pulses in six API answers (`testdata/curbyq/`), on chains signed with a throwaway test
key, with tampered pulses and runs, and against a local stand-in for the API (outages, bad answers, Ctrl-C).

#### Copying NIST for v3 (`copy_nist.py`)

[nist_verify.py](nist_verify.py) checks a NIST Beacon 2.0 pulse with the standard library alone: the certificate's
SHA-512 over its DER encoding must equal the pulse's certificateId, the RSA signature (PKCS#1 v1.5, SHA-512) must
verify over the signed fields, and outputValue must equal SHA-512 of the signed fields followed by the signature.
That is the format NIST's beacon signs and serves. It differs from the 2019 draft NISTIR 8213 in three ways;
[NIST_NOTE_v1.txt](NIST_NOTE_v1.txt) records them and how v3's "as NIST specifies for Beacon 2.0" is read.
[copy_nist.py](copy_nist.py) builds the copy:

```
python copy_nist.py fetch                            # each day's header and the pulse before it, into nist_raw/
python copy_nist.py days                             # verify everything, write nist_days.json and nist_certs.txt
python copy_nist.py verify nist_days.json --certs nist_certs.txt --compare nist_daily.jsonl
```

For each UTC day, `fetch` asks for the pulse at 00:00 (as CONVENTION_v2.txt section 2 does), then walks back
through the pulses that each "previous" value names until it reaches one dated before the day. Each day is then
held as a proof made of pulses NIST signed. A day with a header holds its first pulse and the pulse before it. A
day with no pulse holds the first pulse after it and the pulse before that one, dated before the day. A 404 is
retried on the next run. Today may be fetched once its first pulse is out, so that the last copy, on 31 Dec 2029,
can hold that day. `fetch` fetches each certificate the pulses name once, one request at a time, 0.2 s apart
(about 3,100 days, so roughly 30 minutes). It can be stopped with Ctrl-C and run again, and stops after 20 failed
requests in a row.

`days` verifies every pulse and proof, requires every day in the range to have been fetched, lists every problem
it finds, and then writes nothing if there is one. `nist_days.json` records:
- `first_day` and `last_day`;
- the header days;
- `end`, the pair that proves the empty days after the last header day;
- `empty`, the pairs proving any empty day that the next held day cannot prove because a skipped day lies between;
- `skipped_days`: `--skip-day DAY=REASON` leaves a header day out, and the file records it.

`verify` proves the copy complete offline. Every day from `first_day` to `last_day` must be held, proven empty (by
the next held day's "before" pulse, by `end`, or by its own pair in `empty`), or skipped; anything else is refused.
It lists the skipped days with their reasons. It refuses a copy that starts after 2018-07-23 unless `--partial` is
given, and warns when `last_day` is well before the date the copy says it was made on. That date is only the
copy's own claim, so the publication checks compare `last_day` with the copy's OpenTimestamps time. A raw folder
fetched by an earlier version of this tool lacks the proofs for empty days, so fetch into a new `--raw` folder.

`nist_certs.txt` is the certificate list: one id (the certificate's SHA-512, in either case) per line, optionally
followed by text, which never removes the id, with `#` for comments. v3 trusts only the certificates listed in
`copies/CERTS.txt` in the snapshot, so `verify` needs a list: `copies/CERTS.txt` by default, another with `--certs`,
or `--no-certs` for a self-check that is not the v3 check.

If NIST ever served a pulse that fails verification, a copy holding it would fail as a whole (v3 section 5).
Skipping that day keeps the copy, but section 7 asks for every day. No tool can satisfy both, so the skip is
recorded and shown by `verify`.

NIST's archive has three anomalies, recorded in [NIST_NOTE_v1_A.txt](NIST_NOTE_v1_A.txt):
- From 3 Sep to 23 Oct 2026, pulses name one certificate but are signed with the key of another that NIST later
  names. v3 asks for a certificate the copy holds, not the one named, so `copy_nist.py` tries the named
  certificate first, then each other held certificate, and these pulses pass.
- From 25 Oct to 1 Nov 2022, NIST serves 15 pulses with a wrong "month" value: with the value it signed, the first
  pulse of October 2022, they verify. [NIST_CORRECTIONS_v1.txt](NIST_CORRECTIONS_v1.txt) lists, for each, the
  served and the signed value. `days` restores the signed value only where the served one is exactly as listed,
  and the copy records which pulses it holds restored.
- On 21 Nov 2022, a restart names no previous pulse and does not verify. `fetch` saves such a day as `unlinked`
  instead of failing, and the two days it leaves unprovable are listed with their reasons in
  [NIST_SKIPS_v1.txt](NIST_SKIPS_v1.txt).

`days` reads both lists from next to the tool by default (`--skip-file` and `--corrections` name others).
`verify` requires the copy's skips (days and reasons) and its corrections to be exactly the pinned lists' within
the copy's range (`--skips` and `--corrections` name others). `verify` prints each list's SHA-256 and warns when
it is not the one NIST_NOTE_v1_A.txt pins. In the first copy (`copies/2026-12-20/`, 2018-07-23 to 2026-12-20):
- 2,734 days are held with their header;
- 337 days are proven empty;
- 2 days are skipped;
- 15 pulses are held as NIST signed them.

`python -m pytest -q test_nist_copy.py` tests both tools on 12 real pulses and six of the nine certificates NIST has used
(`testdata/nist/`, saved on Windows as downloaded, so with CRLF line ends, which neither JSON nor PEM depends on),
and on synthetic beacons signed with a throwaway key and served by a local stand-in.

#### The copies (`copies/`, `check_copies.py`)

The copies v3 counts live in [copies/](copies/README.md), one folder per copy date, each holding
`nist_days.json` and `curbyq_runs.json` and, once stamped, each file's completed proof `<file>.ots`.
`copies/INDEX.txt` lists a copy's SHA-256 only in the same commit as its completed proof, and `copies/CERTS.txt`
lists the NIST certificates the copies use, with the address NIST served each from. `python check_copies.py` checks
every listed copy: its SHA-256; that its proof, replayed operation by operation (`ots_proof.py`), commits that
SHA-256 to the Merkle roots `timestamps/BLOCKS.txt` records for its blocks; that git has it committed, unchanged
and not as a symlink; that it was made on the day its folder names and, for NIST, ends on that day; and that it
verifies offline with the tools above. `--unlisted` also checks copies waiting for their proof and prints their
SHA-256. `python -m pytest -q test_copies.py` tests it.

### Forward batches (from 3 Dec 2026)

[SCHEDULE_v2.txt](SCHEDULE_v2.txt) (SHA-256 `766dc6c2517cf49cd0ea24ba69a1b199d5e87673901d047a56660f8705eae6c1`) fixes how later days are scored under v2, so that any
result can be tested on days that did not exist when the rule was written. Batch F1 is 3 Dec 2026 to 28 Feb 2027; after
that, one batch per season (March–May, June–August, September–November, December–February). Each is scored once, after
its last day ends (UTC), in order; F1 to F4 are scored whatever they show. Each report gives the batch alone and all v2
days pooled. One exact match counts as 3σ evidence only if the batch has at most 88 days with a header (p ≤ 1.35×10⁻³);
with 89–92 such days it is reported as null. Two matches give p ≈ 9×10⁻⁷ and three p ≈ 4×10⁻¹⁰ (see the
clarification in [RESULTS.md](RESULTS.md)).
[v2_scored.json](v2_scored.json) records what has been scored, and the scorer refuses a batch that is early, out of
order, or already scored.

```sh
python fetch_daily_nist.py --batch F1                    # from 1 Mar 2027 (UTC); about 90 requests
python header_inbox.py batch F1 nist_F1.jsonl -          # once; "-" while CURBy-Q publishes nothing new
```

**Automatic scoring.** The `v2 forward batches` GitHub workflow ([.github/workflows/v2-batches.yml](../.github/workflows/v2-batches.yml))
does this on GitHub's free runner, on days 1–14 of March, June, September and December, with numpy and scipy installed
only from files whose hashes are listed in [automation/requirements.txt](automation/requirements.txt). For the next batch it:
1. does nothing until the batch has ended, or if the batch was ever claimed: a branch `results/<batch>` exists, or the
   workflow once opened an issue "Forward batch &lt;batch&gt; claimed/scored". Issues stay even if a branch is deleted,
   so a result you reject by deleting its branch is never scored again;
2. stops for you if CURBy-Q published during the batch, or cannot be read (a manual run can record that CURBy-Q is
   confirmed silent when only its API is down);
3. downloads the NIST days and stops for you unless the file is complete and plausible: no day without any answer from
   the beacon, and at least half the days with a header (so an API change cannot use up a batch on empty data);
4. claims the batch before scoring: pushes the data to `results/<batch>` with its SHA-256 and opens the "claimed" issue;
5. scores it once, writes the RESULTS.md section and the scoring record on that branch, and turns the issue into a
   request to review and merge.

If any step fails it opens (or adds to) an issue "v2 forward batches: needs attention" with a link to the run, and the
scoring log is kept as a run artifact for 90 days. Nothing reaches the default branch without your merge: its ruleset
requires a pull request. **Expect to start most batches by hand.** GitHub pauses scheduled workflows in public
repositories after 60 days without activity, and batches are 77–90 days apart. To start one: Actions tab, *v2 forward
batches*; if GitHub shows that the workflow was disabled, click *Enable workflow* first; then *Run workflow*, mode
`score`. Mode `dry-run` (the default) only tests the pipeline and scores nothing. If you
score a batch by hand instead, do not also let the workflow run for it.

**If a batch produced no result** (the run failed after the claim and before scoring finished), do not delete its
branch (the `protect-results` ruleset forbids it anyway). Record it as void in a pull request instead:
`python automation/v2_batch.py void F1 "reason"`, then commit `v2_scored.json` and `RESULTS.md`. A void batch is used
up: it is never scored, it is left out of every pooled result, and the next batch can go ahead (see the dated note in
[RESULTS.md](RESULTS.md)). A batch that produced a result can never be voided, whatever the result: the command checks
GitHub and refuses. The workflow pushes whatever the scorer prints to the batch's branch before it records anything, so if a run
scored a batch but failed to record it, the result is on the branch (`data/v2/result_<batch>.json`): record it with
`python automation/v2_batch.py record FILE.json`.

Results are in [RESULTS.md](RESULTS.md). All four runs are null. Under v1: NIST's beacon over three batches (about 9.5
days, 7.0 million bits, fewer than 8.6×10⁻⁴ steered) and CURBy-Q's 14.3 million Bell-test bits (fewer than 6.1×10⁻⁴);
across all 21.4 million bits, fewer than 5.5×10⁻⁴ were steered (95%). Under v2: no exact header in 2,998 days, and fewer
than 7.5×10⁻³ of header bits steered.

## Quantum-hardware experiments (`experiments/`)

These run on IBM's simulated Heron chip (FakeTorino) by default. Only `run_hardware.py` (below) sends anything to IBM.
Window 1 ran on real hardware on 12 Dec 2026: the cost check and the null test on ibm_fez, free Open Plan. The null
test was null (Delta = −0.00104 ± 0.00171, z = −0.61; ε < 1.5×10⁻², 95%); details and files in
[RESULTS.md](RESULTS.md). The short-gap tests (windows 2 and 3) have not run yet. The 10-qubit plan is far too
large for the free tier and has no hardware path yet; it would need its own pre-registered plan. Section numbers in the scripts refer to the unpublished study "A Hybrid Time-Loop Machine",
which is not in this repository.

| File | What it does |
|---|---|
| `lab_null_test.py` | A/B null test on teleportation: a flag tied to the Bell outcome (test) versus two independent quantum coins (control). The circuits contain no time loop; the test bounds ε, the size of a post-selection effect in one simple model we chose (presence × coupling), not every possible loop effect |
| `short_gap_capsule.py` | The same check with a short delay between the steps. It prints the A−B difference in P(00) and in the match rate, with their errors, not a bound on ε |
| `ten_qubit_loop_experiment.py`, `run_plan_ibm.py` | Return probability of a chaotic 4-qubit chain Bell-paired with 4 partners, which equals its spectral form factor \|Tr U\|²/d². It computes what a post-selected loop would give, using ordinary quantum mechanics; it cannot test whether nature post-selects |
| `capsule_theory_sim.py` | Lloyd's rule and ordinary quantum mechanics compared on the capsule protocol (Deutsch's rule is in `review_checks.py`) |
| `review_checks.py` | Independent checks: classical-copy equivalence, T1 memory error, exact binomial counts, Deutsch fixed point |

```sh
pip install --require-hashes --only-binary :all: -r experiments/requirements-ibm.txt
```

Every file is checked against the SHA-256 hash PyPI publishes for it, so a tampered package is refused (Python 3.12
to 3.14; 38 packages, plus `sspilib` on Windows only). Tested with Python 3.13, qiskit 2.6.2, qiskit-aer 0.18.4, qiskit-ibm-runtime 0.52.1, numpy 2.5.3 and scipy 1.18.1. A real
run of `run_hardware.py` refuses any other version of the Qiskit packages listed there
([experiments/requirements-ibm.txt](experiments/requirements-ibm.txt)), because IBM's API changes between releases.

### Running on a real IBM chip, free, over three windows

[HARDWARE_PLAN_v3.txt](HARDWARE_PLAN_v3.txt) (SHA-256 `6b96ddb08816708ef89b496fe9924b9eeb7e8306505ca31398f63fbfcceae705`) fixes how the null test and the short-gap test run on
IBM hardware and how they are analysed, before any hardware data exist. It replaced
[HARDWARE_PLAN_v2.txt](HARDWARE_PLAN_v2.txt) (SHA-256 `b8dd81d15ce92ed6a670b2ff6a8a3b2fe1f0757923b0e84ba8153dd856004a72`), which had replaced
[HARDWARE_PLAN_v1.txt](HARDWARE_PLAN_v1.txt) (SHA-256 `9f35f25c33b7cdcbb3120b2ebe878578e55efffecbc171f7e2a6fd19b2be14dd`), all on 2 Dec 2026 and all before any hardware run;
section 9 of v2 and of v3 lists what changed. [HARDWARE_PLAN_v3_A.txt](HARDWARE_PLAN_v3_A.txt)
(SHA-256 `2ef3a5ff05a3718eb68c89b028acd80e8e0e7f4eb5f7d086d3b87d71cbd2dae9`), added on 3 Dec after review, clarifies three points of v3 without changing it.
[HARDWARE_PLAN_v3_B.txt](HARDWARE_PLAN_v3_B.txt) (SHA-256 `3b196c1b714f68bf86deca08d74f27dfead91b38ee4ad3fecf6f1d2d7dea7795`), added on
4 Dec after a second audit and its re-review, still before any hardware run, makes the two arms' timing identical (all
measurements end before the flag step, checked before sending), says how interrupted jobs, partial data and jobs with
no data are handled (a test is never resent while an earlier job's outcome is unknown; returned data are saved and
analysed as they are; a job with no data is retried in the next window), and records how usage in resource units is
read. The runner enforces each of these from its ledger. (Three earlier drafts of this addendum, SHA-256 `050c7289…`, `65f19d4a…` and `6c1ced13…`, were revised in
the same pull request after re-reviews found rules the runner did not yet enforce; no draft was merged or used.)

The tests are spread over three 28-day windows, one test per window:

| Window | Command | What runs |
|---|---|---|
| 1 | `cost`, then `null` | cost check (a few seconds), then the A/B null test |
| 2 (28+ days later) | `shortgap --part 1` | short-gap test, gaps 0 and 300 µs |
| 3 (28+ days later) | `shortgap --part 2` | short-gap test, gaps 20 and 100 µs |

`experiments/run_hardware.py` is the only code that can send anything to IBM, and it stops before sending if any of
these fail:
- the account names one instance explicitly, IBM reports it as the free **Open Plan** (plan name contains "Open",
  pricing type "free"), and nothing else (paygo, paid, trial, subscription, unknown) is accepted;
- no test was sent in the previous 28 days (from the ledger `logs/hardware/ledger.jsonl`) and IBM reports no more than
  30 s used in the current window, and the tests before it in the schedule have run. IBM's usage window counts whole
  UTC days, so in practice a window opens at 00:00 UTC the day after the 28 days end: run `check` first;
- the projected chip time, from a cost measured on the same real chip and multiplied by 1.5, is under 300 s (half the
  free 10 minutes, whatever extra free time IBM may grant) and under the free time left minus 60 s;
- every circuit of the job sits on the same physical qubits, and arms A and B compile to the same gate counts (each
  job is placed against that day's calibration, so the two short-gap parts will usually use different qubits);
- you type `YES` after seeing the chip, the shots and the projected time.

IBM now counts usage in resource units (1 RU = 1 minute of QPU time for standard workloads) and may stop reporting the
older seconds fields; the runner reads both and uses the more cautious figure, and with neither it assumes 0 s are left.
Every job also carries `max_execution_time`, so IBM itself stops it at its cap (15 s for a cost check). If the runner
is interrupted while a test job is waiting, the job still runs on IBM: `python run_hardware.py retrieve JOB_ID` fetches
its result later without sending anything, and the data count as that window's test. Until that job is resolved, the
same test is not sent again. If a send never received a job ID, check IBM's Workloads page: `link ATTEMPT JOB_ID` then
`retrieve` if a job is there (`unlink ATTEMPT` undoes a wrong link without changing the send time; an unlinked job ID is
never used again), or `nodata ATTEMPT` if there is none (the runner
prints the attempt id). Raw results are always saved as returned (`raw_*.pkl`); a job whose results this runner cannot
read is never counted as completed, and the cost check reads its own results first so that such a problem shows up
before window 1.

One-time setup, before window 1:
1. Sign in at [quantum.cloud.ibm.com](https://quantum.cloud.ibm.com) (IBM Quantum Platform, not the general IBM
   Cloud console) and open the **Instances** page ([quantum.cloud.ibm.com/instances](https://quantum.cloud.ibm.com/instances)).
   Make sure your account has **only one instance, on the Open Plan** (us-east). IBM charges only non-Open instances
   (such as Pay-As-You-Go); if any other instance exists, delete it or stop here.
2. Copy that instance's **CRN** (the long `crn:v1:bluemix:public:quantum-computing:...` string, not its name). The CRN
   is an address, not a password.
3. Install the pinned packages (above).

Your API key is never saved. The commands that contact IBM (`check`, `cost`, `null`, `shortgap`, `retrieve`) ask for
the CRN (or take `--instance CRN`) and then for the key at a hidden prompt; nothing appears as you paste it. The key
goes straight to IBM's library for that run only, and is never written to disk, printed or logged. Do not use
`save_account`: it stores the key in plain text. A saved account is never used; the runner only checks whether that
file exists, without opening it, and warns if it does.

The runner stops before asking for the key if a setting in the environment could send the key elsewhere, expose it,
weaken the certificate checks or skip the plan check: `IAM_URL`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `SSLKEYLOGFILE`,
`QISKIT_IBM_RUNTIME_LOG_FILE`, `QISKIT_IBM_RUNTIME_LOG_LEVEL=DEBUG`, `QISKIT_FUNCTIONS_EXPERIMENTAL`, `QISKIT_IBM_TOKEN`,
any `GLOBAL_SEARCH*`, `GLOBAL_CATALOG*` or `RESOURCE_CONTROLLER*` setting, `IBM_CREDENTIALS_FILE`, `VCAP_SERVICES`, or an
`ibm-credentials.env` file in the current or home folder (IBM's cloud SDK takes addresses for the plan lookup from
these). A proxy on its own is allowed and mentioned: the connection stays encrypted end to end through it. The CRN must
be a us-east one (Open Plan instances exist only there), and the key may contain only letters, digits, `-` and `_`.
If you paste the key at the CRN prompt by mistake, it shows on screen: delete that key on IBM's API keys page.
IBM's library prints "Loading account with the given token. A saved account will not be used."; that is expected.
If sign-in fails, the runner shows the reason IBM's library wrapped (its HTTP status or network error, with the key
blanked) and what it means: a rejected key, a temporary problem at IBM (try again in a minute), or no connection.

The safest habit is to create a key on the IBM Quantum Platform dashboard just before a window's commands and delete it
on IBM's API keys page once they have finished (`retrieve`, if ever needed, works with a new key). IBM's optional
promotion of extra free minutes is not needed for these tests and has not been tried with the runner.

Then, from `experiments/`, start with the check, which sends nothing:

```sh
python run_hardware.py check
```

It must show the instance with `plan` containing "Open", `pricing: 'free'`, and about 600 s of free time left. If it
shows anything else, stop there: do not run `cost`.

Add `--fake` to any command to rehearse locally on IBM's simulated chip; rehearsal files go to
`logs/hardware/rehearsal/`, which git ignores and a real run never reads. `test_run_hardware.py` checks the safeguards:
paid, trial and unknown instances, wrong CRNs, the hidden key prompt (never saved, printed or asked for when a risky
setting is present), rehearsal costs, the 300 s ceiling, the one-test-per-window rule
and the shared qubit placement.

**ER = EPR and the wording rule.** In holographic models, entanglement is tied to spacetime geometry, and ER = EPR
conjectures that entangled systems are joined by Einstein–Rosen bridges
([Maldacena & Susskind 2013](https://arxiv.org/abs/1306.0533)). The tests here do not test ER = EPR: they test one
specific post-selection hypothesis. The 10-qubit circuit is not a wormhole experiment either. Unlike the 2022
traversable-wormhole experiment on Google's Sycamore processor ([Jafferis et al.](https://doi.org/10.1038/s41586-022-05424-3)),
whose interpretation was disputed ([Kobrin, Schuster & Yao](https://arxiv.org/abs/2302.07897); the authors replied in
[arXiv:2303.15423](https://arxiv.org/abs/2303.15423)), it couples nothing
between the two halves and sends no message. Its results are to be described as a spectral form factor (return
probability), never as scrambling, teleportation or a wormhole. This rule was set on 30 Nov 2026 and corrected the
same day after review, before any hardware data existed.

## What a result would mean

A null result is expected, and it cannot tell "nature does not post-select" from "nobody chose to send". A positive
result would have to replicate on unseen pulses, on a second archive and in a blinded rerun, and a flaw in the
source or the analysis would be far likelier than new physics.
