# Copies of the archives for CONVENTION_v3.txt

CONVENTION_v3.txt section 5 scores only days held in the copies listed in `INDEX.txt` here, as the folder stands
in the last full Software Heritage snapshot before 21:00 UTC on 31 December 2029. A copy counts only if
`INDEX.txt` gives its SHA-256, its completed OpenTimestamps proof sits next to it, and every pulse in it verifies.

## What a copy is

Each file listed in INDEX.txt is a copy for section 5, and is checked and counted on its own. The files made on
one UTC day, one per archive, together form that day's copy for section 7. Each holds every day of its archive
from the archive's first day up to and including that day, and sits in a folder named by that day.

## Layout

- `INDEX.txt`: one line per counted copy, `<SHA-256>  <path>`. A copy is added only in the same commit as its
  completed proof (section 7).
- `CERTS.txt`: the NIST certificates the copies use (SHA-512 of each certificate's DER encoding, NIST's
  certificateId), each with the address NIST served it from. NIST copies verify only against certificates listed here.
- `<YYYY-MM-DD>/nist_days.json`: a NIST copy made by `copy_nist.py days` on that UTC day, ending on that day.
- `<YYYY-MM-DD>/curbyq_runs.json`: a CURBy-Q copy made by `copy_curbyq.py runs` on that UTC day.
- `<YYYY-MM-DD>/<file>.ots`: the copy's completed OpenTimestamps proof.
- `../timestamps/BLOCKS.txt`: the Bitcoin blocks the proofs name, each with the Merkle root checked against a
  Bitcoin node or a public block explorer.

## Copies

| Folder | Copy | Covers | Holds | SHA-256 | Listed in INDEX.txt |
|---|---|---|---|---|---|
| `2026-12-20/` | `nist_days.json`, made 2026-12-20T18:28:56Z | 2018-07-23 to 2026-12-20, 3,073 days | 2,734 days with a header, 337 proven empty, 2 skipped (NIST_NOTE_v1_A.txt), 15 pulses held as NIST signed them; 9 certificates | `b8b7f9a94c64f22b218288a36b03d6e563660723b9cff0baac1707bf2e8e55f2` | yes, with its proof: Bitcoin blocks 980979 and 980983 (2026-12-20) |
| `2026-12-20/` | `curbyq_runs.json`, made 2026-12-20T18:40:19Z | the whole chain, rounds from 2023-10-26 to 2025-08-22 (none since) | 281 days with a header, each with its run of pulses and the chain record | `699606a50b910768962b4754f3aa5c801a9d8445b1b02e1d476d933b0ed348f5` | yes, with its proof: Bitcoin blocks 980979 and 980983 (2026-12-20) |

Both copies match the earlier runs' headers on every day they share: NIST's matches run 4 except 2022-11-21,
which run 4 took without checking signatures (NIST_NOTE_v1_A.txt section 3); CURBy-Q's matches run 2 except the
one day CURBY_NOTE_v1_B.txt records.

## Adding a copy

1. On one UTC day, after 00:05 UTC, make both files: `copy_nist.py fetch --last <that day>` then `days`, and
   `copy_curbyq.py fetch` then `runs`. (`fetch`'s default last day is today; `--last` makes it explicit.) Check
   each with `verify`, put both in `copies/<that day>/`, and run `python check_copies.py --unlisted`. On
   31 December 2029 the day is 2029-12-31. If NIST has not published that day's first pulse yet (an outage),
   the NIST copy ends on the day before; `check_copies.py` notes this and accepts it, since no copy made that day
   could hold the day. If NIST publishes it later that day, remake the NIST copy.
2. Stamp the exact bytes: `ots stamp --timeout 30 <file>`, after checking its SHA-256 (`certutil -hashfile <file>
   SHA256` on Windows). The client sends it to four public calendars; section 7 asks for at least two not run by
   this project.
3. When `ots upgrade` reports the timestamp complete (usually a few hours), check each block it names (height,
   hash, Merkle root) with `ots verify` or a public block explorer and add it to `timestamps/BLOCKS.txt`. Then
   commit `<file>.ots`, its line in `INDEX.txt` and those blocks together, in one commit.
4. After merging, on a fresh clone of branch `ccr-98809c42-ig5pwq` (the only branch section 5 reads), run
   `python check_copies.py`; it must end with "OK".
5. Ask Software Heritage to save the repository (https://archive.softwareheritage.org/save/).

Copies are made at least every three months, and every day from 24 to 31 December 2029 (section 7).
