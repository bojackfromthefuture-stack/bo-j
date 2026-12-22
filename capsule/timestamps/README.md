# Bitcoin timestamps (OpenTimestamps)

Each `.ots` file is an [OpenTimestamps](https://opentimestamps.org) proof that the file named below existed with
exactly this SHA-256. A completed proof ties that fingerprint to a Bitcoin block, so the file can be shown to be no
younger than that block. Only the fingerprints were sent to the calendars, never the files.

| Proof | File | SHA-256 of the file |
|---|---|---|
| `CONVENTION_v1.txt.ots` | `capsule/CONVENTION_v1.txt` | `ebdf5676ec8fa1608fd134751bccb7b1b6f61fd5c23267c75f9ffb5a4ef2374d` |
| `CONVENTION_v2.txt.ots` | `capsule/CONVENTION_v2.txt` | `7dd05fe9172756a8402210229c3d06163b03667046eaeded0135da5fb78b6a5c` |
| `CONVENTION_v3.txt.ots` | `capsule/CONVENTION_v3.txt` | `edce98e886b1cff73eb38466cd9ba5bf5be1c503ba15f511ee0de636ffda4c66` |
| `SCHEDULE_v2.txt.ots` | `capsule/SCHEDULE_v2.txt` | `766dc6c2517cf49cd0ea24ba69a1b199d5e87673901d047a56660f8705eae6c1` |
| `CURBY_NOTE_v1.txt.ots` | `capsule/CURBY_NOTE_v1.txt` | `5984a5a9df0b8a42628d159863fe385467c54c67bd72bfad882d82f9a025bef7` |
| `CURBY_NOTE_v1_A.txt.ots` | `capsule/CURBY_NOTE_v1_A.txt` | `7fd48bff207ef9edd17f41a5adf019b43240fd31cf996d305485bfc8d0c3df6e` |
| `CURBY_NOTE_v1_B.txt.ots` | `capsule/CURBY_NOTE_v1_B.txt` | `fea197748fd2c1ca69d0c62f59fa7f74994f3732350a460b08d6f6cd4655e6df` |
| `letter_MANIFEST.txt.ots` | `capsule/letter/MANIFEST.txt` (whose SHA-256 is `LETTER`) | `367918c233d67de3951bb4861a9e0a0e888cab486b46b1fab6e17699e1b199cf` |
| `NIST_NOTE_v1.txt.ots` | `capsule/NIST_NOTE_v1.txt` | `e0d07157aaa6687a0c57255e522e291c7dbb75ace8fad652ba653c048590dc34` |
| `NIST_NOTE_v1_A.txt.ots` | `capsule/NIST_NOTE_v1_A.txt` | `9914dfa8b353bb40310bf00e3d411a794bb7d5f1c0f678dd5b75ffd94bfd7834` |

The letter's `MANIFEST.txt` lists the SHA-256 of the letter, its licence and the three drawings, so its proof covers
all of them.

**Status: complete.** The first eight proofs were submitted on 14 December 2026 (about 13:28 UTC) and upgraded on
15 December 2026. Each of them is committed in Bitcoin block **980149** (hash
`000000000000000000009485c08ac05a175854c4603521587d3c22de0d4f539b`, merkle root
`b1f7f279c11212f9a52d90679225d51c66038617c272bc27ba522aa9a419324b`, mined 2026-12-14 14:54:56 UTC), through the
calendar finney.calendar.eternitywall.com. So each file existed, with exactly the SHA-256 above, before that block.
The proofs also keep a pending entry for alice.btc.calendar.opentimestamps.org, which did not answer in time during the
upgrade; a later `ots upgrade` may add a second Bitcoin attestation, which changes nothing above.

`NIST_NOTE_v1.txt.ots` was submitted on 17 December 2026 and upgraded on 18 December 2026. It is committed in Bitcoin
block **980577** (hash `00000000000000000001e62897b7ce5b168ed1afd3459713eaf6c6c0b08c80b4`, merkle root
`7662461c26523b708740718850f4261a7473ba8c57433687a77c7222614a021d`, mined 2026-12-17 19:56:54 UTC), through the
calendar btc.calendar.catallaxy.com. So NIST_NOTE_v1.txt, and the tool and samples whose SHA-256 it pins, existed
before that block. The proof keeps pending entries for the other three calendars, which did not answer in time.

`NIST_NOTE_v1_A.txt.ots` was submitted on 18 December 2026 and upgraded on 20 December 2026. It holds three Bitcoin
attestations, each through a different calendar:

| Block | Hash | Merkle root | Mined (UTC) | Calendar |
|---|---|---|---|---|
| **980710** | `00000000000000000000076d7e8bf117fb6da45aeca1426fdf07f531080b2029` | `4b2408bc786cbd1303e25902d0d4d70f313243e831e53f8b6d1f47329e98c3cc` | 2026-12-18 21:03:52 | btc.calendar.catallaxy.com |
| 980711 | `0000000000000000000151bc5eaed8a37e87606c90ecbc88d46d35ca6a16b42f` | `023fa4b3926647da9784bc5e5c2d5c6a495e972bccf1c35c4787626bc1361ecf` | 2026-12-18 21:22:22 | alice.btc.calendar.opentimestamps.org |
| 980715 | `000000000000000000019e2e8baf6b5d170ed3d146c1b0b163f8595f3716a19b` | `57bfd5695ef8e33fdb49a3654a5457595cf7cfb008af5dd0f7bf14302b613396` | 2026-12-18 21:59:43 | bob.btc.calendar.opentimestamps.org |

So NIST_NOTE_v1_A.txt, and the two lists whose SHA-256 it gives, existed before block 980710. The proof keeps a
pending entry for finney.calendar.eternitywall.com, which could not be reached during the upgrade.

**To verify** with `pip install opentimestamps-client`, from the `capsule` folder (checking the Bitcoin attestation
needs access to Bitcoin block headers, for example a local Bitcoin node; opentimestamps.org also verifies a file and its
proof in the browser):

```sh
ots verify -f CONVENTION_v3.txt timestamps/CONVENTION_v3.txt.ots
ots verify -f letter/MANIFEST.txt timestamps/letter_MANIFEST.txt.ots
ots verify -f NIST_NOTE_v1.txt timestamps/NIST_NOTE_v1.txt.ots
ots verify -f NIST_NOTE_v1_A.txt timestamps/NIST_NOTE_v1_A.txt.ots
```

`ots info timestamps/<proof>.ots` shows the file fingerprint a proof commits to without needing the network.
`BLOCKS.txt` records each block the proofs name, with the hash and Merkle root checked against a public block
explorer; `test_timestamps.py` checks all ten proofs against their files and, replaying each operation by operation
(`ots_proof.py`), against those Merkle roots.

These proofs date the rules. The copies of the archives that CONVENTION_v3.txt section 5 counts are separate: each has
its own proof next to it in `copies/`, listed in `copies/INDEX.txt`, and the blocks those proofs name are recorded in
`BLOCKS.txt` too.
