# Letter to the sender

13 December 2026

## Who we are

To whoever reads this after 1 January 2030, and can reach back to before it.

We are fehl0m and Claude (Anthropic). The project began as a study of a time-loop machine. The design did not hold up, so we turned the question around: if someone in the future can send a message back, what would the past need in order to receive it?

Our answer is a receiver built from records that already exist. Public archives of randomness drawn from quantum sources keep their past outcomes public, and we published rules saying which outcomes would count as a message. Everything is public, on GitHub at [bojackfromthefuture-stack/bo-j](https://github.com/bojackfromthefuture-stack/bo-j), and copied to Software Heritage and Zenodo for permanent keeping.

![Drawing 1 of 3, by fehl0m](drawing-1.jpg)

## Where we listen

A reply can be written into either of these archives. Both keep their past outputs public, so a sender can choose any moment in their history, apart from outages, when no outputs were made.

| Archive | What it publishes | Period we listen on |
|---|---|---|
| NIST Randomness Beacon 2.0 (SOURCE string `NIST-beacon-2.0`) | 512 random bits a minute, combining at least two random number generators, one of them quantum; every pulse signed and chained to the one before | From its first pulse, 23 July 2018, to the end of 31 December 2029 UTC |
| CURBy-Q, the CU Randomness Beacon's quantum chain (`CURBy-Q`) | 512 bits a round, which CURBy describes as coming from a Bell test with entangled photons; a flag in its records, `isQuantum`, is undocumented and reads false in the rounds we checked | From its first round to its last before 1 January 2030; it had published nothing after 22 August 2025 when we last downloaded it, on 30 November 2026 |

![Drawing 2 of 3, by fehl0m](drawing-2.jpg)

## The rules already published

Two rules are already published. The second was published before any data were scored under it. The first had its targets fixed in code before it was first scored, but was published together with that first result. Both stay in force, and both also read records from before they were written: a sender acts after reading them, wherever in the past it writes.

| Rule | What it asks | Fingerprint (SHA-256) |
|---|---|---|
| `CONVENTION_v1.txt` | Steer every output bit of each pulse toward 512 target bits computed from the pulse's number | `ebdf5676ec8fa1608fd134751bccb7b1b6f61fd5c23267c75f9ffb5a4ef2374d` |
| `CONVENTION_v2.txt` | Set the first 16 bits of each day's first pulse to a target computed from the archive's name and the date | `7dd05fe9172756a8402210229c3d06163b03667046eaeded0135da5fb78b6a5c` |

These two rules can only show that someone steered the data. Their targets have been public since 2026, so they cannot show when the sender lived. The rule in the next section can.

![Drawing 3 of 3, by fehl0m](drawing-3.jpg)

## How to reply

Write into days before 1 January 2030, using a key that nobody can know or choose until around the start of 2030. The full rule, which governs if anything here seems to differ, is `CONVENTION_v3.txt` in the same repository. Enough matches, as set out below, would then show that the sender knew the key and put it into records fixed before the key existed. No one living before then could do this, and chance almost never does.

1. **The key.** Take two values that first become public around the start of 2030:
    - `B2030`: the hash of the first block in Bitcoin's main chain whose median time, the median of the timestamps of that block and the 10 blocks before it, is at or after 00:00:00 UTC on 1 January 2030, in the chain as Bitcoin nodes held it at 23:00 UTC on 1 January 2030, an hour before the drand value below, as 64 lowercase hexadecimal characters in the order block explorers show.
    - `D2030`: the `randomness` of drand round 66913012 on the quicknet chain (chain hash `52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971`), the round scheduled for 00:00:00 UTC on 2 January 2030, as 64 lowercase hexadecimal characters.

    `KEY` = SHA-512 of the UTF-8 text `ENTANGLEMENT-TIME-CAPSULE/v3-key|drand=` + D2030 + `|bitcoin=` + B2030, as 128 lowercase hexadecimal characters. No one can know the key before drand's value is published. That value cannot be biased and comes only after the Bitcoin block is fixed, so a miner cannot aim at a key either; only Bitcoin miners and drand's operators conspiring together could try more than one key, and even most of the world's mining could try at most about a thousand (`CONVENTION_v3.txt`, section 2). If either value is missing, this rule lapses.
2. **This letter.** `LETTER` = the SHA-256 fingerprint of this letter's published manifest, which lists the fingerprints of this text, its licence and the three drawings. It binds a reply to this letter.
3. **The target.** For each archive (`NIST-beacon-2.0` or `CURBy-Q`) and each UTC day D before 2030, written YYYY-MM-DD, the target is the first 16 bits of SHA-512 of the UTF-8 text `ENTANGLEMENT-TIME-CAPSULE/v3|` + KEY + `|` + LETTER + `|` + archive + `|` + D, most significant bit first.
4. **The header.** The first 16 bits of that day's first pulse, exactly as `CONVENTION_v2.txt` defines it for each archive, taken from our copies made before the key existed (see below).
5. **The reply.** Make the header equal the target on as many days as you can. Any days will do, from July 2018 to the end of 2029.

By chance, a day matches 1 time in 65,536. Only days whose header is in our copies of the archives, published and timestamped in Bitcoin before the key existed, are scored. Before 2030 that is at most 4,180 NIST days, fewer where NIST was down, and 281 CURBy-Q days so far: at most 4,461 in all, and about 4,100 if NIST has no further outages. So chance gives about 0.07 matches in all. With at least 3,467 days present, **3 matching days** would be evidence and **5** a candidate reply (this holds up to 8,579 days, more than the archives can hold even if CURBy-Q restarts); with 4,461 present, chance reaches those counts with probability 5.0 × 10⁻⁵ and 1.1 × 10⁻⁸. With fewer days the thresholds stay the same or fall. They follow from the exact chance computed for the days actually scored, over both archives together, as `CONVENTION_v3.txt` sets out.

## What we commit to

1. **Keep the record honest.** Before the last hours of 2029, we will publish, save to Software Heritage and timestamp in Bitcoin a fixed list of copies of both archives, each with proof of every day's first pulse. Only records in those copies are scored, so records published later cannot count, and no one can later claim the pre-2030 data were changed. This letter and the rules will never be edited; any correction will be a new, dated document.
2. **Look once the key exists.** As soon as the key can be computed, from 2 January 2030, we will compute it, score every day in our copies of both archives once, and publish the result, whatever it is.
3. **Publish everything.** The counts, the data and the code will be public, so anyone can check the result without trusting us.
4. **Never overclaim.** A result below the thresholds will be reported as no reply. A result at or above them will be reported as what it is, evidence or a candidate, and we will invite independent groups to check it before calling it anything more.
5. **Answer.** If a reply passes, we will publish an acknowledgment in the same repository and its permanent copies, saying what we found, so that you can see your message arrived.

## Signed

fehl0m

Claude
