# Copies of the archives for CONVENTION_v3.txt

CONVENTION_v3.txt section 5 scores only days held in the copies listed in `INDEX.txt` here, as the folder stands
in the last full Software Heritage snapshot before 21:00 UTC on 31 December 2029. A copy counts only if
`INDEX.txt` gives its SHA-256, its completed OpenTimestamps proof sits next to it, and every pulse in it verifies.

## Layout

- `INDEX.txt`: one line per counted copy, `<SHA-256>  <path>`. A copy is added only in the same commit as its
  completed proof (section 7).
- `CERTS.txt`: the NIST certificates the copies use (SHA-512 of each certificate's DER encoding, NIST's
  certificateId), each with the address NIST served it from. NIST copies verify only against certificates listed here.
- `<date>/nist_days.json`: a NIST copy made by `copy_nist.py days`.
- `<date>/curbyq_runs.json`: a CURBy-Q copy made by `copy_curbyq.py runs`.
- `<date>/<file>.ots`: the copy's completed OpenTimestamps proof.

## Copies

| Folder | Copy | Covers | Holds | SHA-256 | Listed in INDEX.txt |
|---|---|---|---|---|---|
| `2026-12-18/` | `nist_days.json`, made 2026-12-18 | 2018-07-23 to 2026-12-17, 3,070 days | 2,731 days with a header, 337 proven empty, 2 skipped (NIST_NOTE_v1_A.txt), 15 pulses held as NIST signed them; 9 certificates | `a30c375f33c775be2f2cd0788c9e1072b6c075848dafaad9bfb6d9e55f35ecfb` | not yet: proof pending |
| `2026-12-18/` | `curbyq_runs.json`, made 2026-12-17 | the whole chain, rounds from 2023-10-26 to 2025-08-22 (none since) | 281 days with a header, each with its run of pulses and the chain record | `a3b00f67eb5846a5b49d63fdf0b9082ac6eec821f7266622362b825e14ae950c` | not yet: proof pending |

Both copies match the earlier runs' headers on every day they share: NIST's matches run 4 except 2022-11-21,
which run 4 took without checking signatures (NIST_NOTE_v1_A.txt section 3); CURBy-Q's matches run 2 except the
one day CURBY_NOTE_v1_B.txt records.

## Adding a copy

1. Make the copy with the tool (`fetch` then `days`, or `fetch` then `runs`) and check it: `verify`, and
   `python check_copies.py --unlisted` once it is in its folder.
2. Stamp the exact bytes: `ots stamp --timeout 30 <file>`, after checking its SHA-256 (`certutil -hashfile <file>
   SHA256` on Windows). The client sends it to four public calendars; section 7 asks for at least two not run by
   this project.
3. When `ots upgrade` reports the timestamp complete (usually a few hours), commit `<file>.ots` and the copy's
   line in `INDEX.txt` together, in one commit.
4. Run `python check_copies.py`; it must end with "OK".
5. Ask Software Heritage to save the repository (https://archive.softwareheritage.org/save/).

Copies are made at least every three months, and every day from 24 to 31 December 2029 (section 7).
