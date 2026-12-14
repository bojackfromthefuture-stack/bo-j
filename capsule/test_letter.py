"""Checks for the letter to the sender and CONVENTION_v3.txt: fingerprints, the worked examples, the
threshold table, the key moment and the drawings' bytes. Standard library only."""
import datetime as dt
import hashlib
import math
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
LETTER_DIR = HERE / "letter"
FILES = ["LETTER.md", "LICENSE.txt", "drawing-1.jpg", "drawing-2.jpg", "drawing-3.jpg"]
P = 2.0 ** -16
CHAIN_HASH = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(path):
    return path.read_text(encoding="utf-8")


# ---- reference implementation of CONVENTION_v3 sections 2 and 4 ----
def v3_key(d2030, b2030):
    s = "ENTANGLEMENT-TIME-CAPSULE/v3-key|drand=" + d2030 + "|bitcoin=" + b2030
    return hashlib.sha512(s.encode("utf-8")).hexdigest()


def v3_target(key, letter, source, day):
    s = "ENTANGLEMENT-TIME-CAPSULE/v3|" + key + "|" + letter + "|" + source + "|" + day
    return int.from_bytes(hashlib.sha512(s.encode("utf-8")).digest()[:2], "big")


def bitcoin_block_hash(header_hex):
    """Double SHA-256 of the 80-byte header, in display (byte-reversed) order."""
    header = bytes.fromhex(header_hex)
    assert len(header) == 80
    return hashlib.sha256(hashlib.sha256(header).digest()).digest()[::-1].hex()


GENESIS_HEADER = ("01000000" + "00" * 32
                  + "3ba3edfd7a7b12b27ac72c3e67768f617fc81bc3888a51323a9fb8aa4b1e5e4a"
                  + "29ab5f49" + "ffff001d" + "1dac2b7c")
GENESIS_HASH = "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"

EXAMPLE_D = hashlib.sha256("made-up drand 2030".encode("utf-8")).hexdigest()
EXAMPLE_B = hashlib.sha256("made-up bitcoin 2030".encode("utf-8")).hexdigest()
CASES = [("both values", EXAMPLE_D)]
COLUMNS = [("NIST-beacon-2.0", "2018-07-23"), ("NIST-beacon-2.0", "2029-12-31"), ("CURBy-Q", "2025-08-22")]


def vector_lines(letter):
    lines = ["   case               KEY begins          NIST 2018-07-23  NIST 2029-12-31  CURBy-Q 2025-08-22"]
    for name, d in CASES:
        key = v3_key(d, EXAMPLE_B)
        t = [f"{v3_target(key, letter, src, day):04x}" for src, day in COLUMNS]
        lines.append(f"   {name:<18} {key[:16]}... {t[0]:<16} {t[1]:<16} {t[2]}")
    return lines


# ---- binomial ----
def sf(k, n):
    """P(K >= k) for K ~ Binomial(n, 2^-16)."""
    return 1.0 - sum(math.comb(n, j) * P ** j * (1 - P) ** (n - j) for j in range(k))


def smallest_k(n, threshold):
    """Smallest K with P(K' >= K) <= threshold, or None if no K <= n reaches it."""
    for k in range(n + 1):
        if sf(k, n) <= threshold:
            return k
    return None


def threshold_rows(n_max=13873):
    rows, start, prev = [], 1, None
    for n in range(1, n_max + 1):
        cur = (smallest_k(n, 1.35e-3), smallest_k(n, 2.87e-7))
        if prev is not None and cur != prev:
            rows.append((start, n - 1) + prev)
            start = n
        prev = cur
    rows.append((start, n_max) + prev)
    return rows


def threshold_lines():
    lines = ["     N               evidence   candidate"]
    for a, b, e, c in threshold_rows():
        rng = f"{a:,}" if a == b else f"{a:,} - {b:,}"
        cand = "impossible" if c is None else f"K >= {c}"
        lines.append(f"     {rng:<15} K >= {e:<5} {cand}")
    lines.append("   N above 8,579 cannot occur before 2030: the archives hold at most 5,576 days even if CURBy-Q")
    lines.append("   restarted on 13 Dec 2026 and published every day.")
    return lines


def letter_value():
    return sha256(LETTER_DIR / "MANIFEST.txt")


def jpeg_markers(data):
    assert data[:2] == b"\xff\xd8"
    i, out = 2, []
    while True:
        assert data[i] == 0xFF
        m = data[i + 1]
        out.append(m)
        length = int.from_bytes(data[i + 2:i + 4], "big")
        if m == 0xDA:
            scan = i + 2 + length
            assert data.index(b"\xff\xd9", scan) == len(data) - 2, "data after the end of the image"
            return out
        i += 2 + length


# ---- tests ----
def test_manifest_lists_exactly_the_files_with_their_fingerprints():
    lines = (LETTER_DIR / "MANIFEST.txt").read_text(encoding="ascii").splitlines()
    entries = [line.split("  ") for line in lines]
    assert [name for _, name in entries] == FILES
    for digest, name in entries:
        assert digest == sha256(LETTER_DIR / name), name
    assert sorted(p.name for p in LETTER_DIR.iterdir()) == sorted(FILES + ["MANIFEST.txt"])


def test_letter_value_in_convention_v3_and_readme():
    v3 = text(HERE / "CONVENTION_v3.txt")
    assert re.search(r"LETTER = ([0-9a-f]{64})", v3).group(1) == letter_value()
    assert re.search(r"LETTER = ([0-9a-f]{64})", text(HERE / "README.md")).group(1) == letter_value()


def test_v3_fingerprint_in_readme():
    readme = text(HERE / "README.md")
    assert re.search(r"CONVENTION_v3.txt's SHA-256 is\s+`([0-9a-f]{64})`", readme).group(1) == \
        sha256(HERE / "CONVENTION_v3.txt")


def test_worked_example_in_v3():
    v3 = text(HERE / "CONVENTION_v3.txt").splitlines()
    for line in vector_lines(letter_value()):
        assert line in v3, line


def test_genesis_example_in_v3():
    assert bitcoin_block_hash(GENESIS_HEADER) == GENESIS_HASH
    v3 = text(HERE / "CONVENTION_v3.txt")
    assert GENESIS_HEADER in v3 and GENESIS_HASH in v3


def test_threshold_table_in_v3():
    v3 = text(HERE / "CONVENTION_v3.txt").splitlines()
    for line in threshold_lines():
        assert line in v3, line


def test_letter_and_v3_agree_on_the_key_strings():
    letter = text(LETTER_DIR / "LETTER.md")
    v3 = text(HERE / "CONVENTION_v3.txt")
    for s in ["ENTANGLEMENT-TIME-CAPSULE/v3-key|drand=", "|bitcoin=", "ENTANGLEMENT-TIME-CAPSULE/v3|",
              CHAIN_HASH, "66913012", "2 January 2030", "23:00 UTC on 1 January 2030", "about 1,800",
              "CONVENTION_v3.txt"]:
        assert s in letter, s
    for s in ['"ENTANGLEMENT-TIME-CAPSULE/v3-key|drand="', '"|bitcoin="', CHAIN_HASH, "66913012",
              "1893456000", "1893542400", "1893538800", "1692803367", "2029-12-30T00:00:00Z",
              "capsule/copies/C_RECORDS.txt", "capsule/copies/DRAND_SUCCESSOR.txt"]:
        assert s in v3, s
    for s in [letter, v3]:
        assert "NIST=" not in s and "N2030" not in s and "66884212" not in s


def test_text_files_are_lf_utf8():
    for path in [LETTER_DIR / "LETTER.md", LETTER_DIR / "LICENSE.txt", LETTER_DIR / "MANIFEST.txt",
                 HERE / "CONVENTION_v3.txt"]:
        data = path.read_bytes()
        assert b"\r" not in data and data.endswith(b"\n"), path.name
        data.decode("utf-8")


def test_drawings_carry_no_metadata_segments():
    allowed = {0xE0, 0xE2, 0xDB, 0xC0, 0xC4, 0xDD, 0xDA}  # JFIF, ICC, tables, baseline frame, scan
    for name in FILES[2:]:
        markers = jpeg_markers((LETTER_DIR / name).read_bytes())
        assert set(markers) <= allowed, (name, [hex(m) for m in markers])


def test_rule_fingerprints_quoted_in_the_letter():
    letter = text(LETTER_DIR / "LETTER.md")
    for name in ["CONVENTION_v1.txt", "CONVENTION_v2.txt"]:
        row = next(line for line in letter.splitlines() if f"`{name}`" in line)
        assert re.search(r"`([0-9a-f]{64})`", row).group(1) == sha256(HERE / name)


def test_key_moments():
    b_time = int(dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc).timestamp())
    d_time = int(dt.datetime(2030, 1, 2, tzinfo=dt.timezone.utc).timestamp())
    assert (b_time, d_time) == (1893456000, 1893542400)
    genesis, period = 1692803367, 3
    assert (d_time - genesis) % period == 0
    assert (d_time - genesis) // period + 1 == 66913012
    c_time = int(dt.datetime(2030, 1, 1, 23, tzinfo=dt.timezone.utc).timestamp())
    assert c_time == 1893538800 == d_time - 3600
    # v3 s2: at most about 1,800 keys (about three days of blocks to C, x4 for one retarget)
    assert (71 * 6) * 4 <= 1800
    assert round(1 - (1 - sf(3, 4461)) ** 1800, 2) == 0.09
    assert f"{1 - (1 - sf(5, 4461)) ** 1800:.1e}" == "2.1e-05"


def test_day_counts_and_thresholds():
    nist = (dt.date(2029, 12, 31) - dt.date(2018, 7, 23)).days + 1
    assert nist == 4180 and nist + 281 == 4461
    assert 2717 + (nist - 3055) + 281 == 4123          # "about 4,100 if NIST has no further outages"
    assert round(4461 * P, 2) == 0.07
    for n in [3466, 3467, 4123, 4461, 8579, 8580]:
        ok = (smallest_k(n, 1.35e-3), smallest_k(n, 2.87e-7)) == (3, 5)
        assert ok == (3467 <= n <= 8579), n
    curby_restart_max = (dt.date(2029, 12, 31) - dt.date(2026, 12, 13)).days + 1
    assert nist + 281 + curby_restart_max == 5576 < 8579
    assert threshold_rows()[-1] == (8580, 13873, 3, 6)
    assert smallest_k(13874, 1.35e-3) == 4
    assert f"{sf(3, 4461):.1e}" == "5.0e-05" and f"{sf(5, 4461):.1e}" == "1.1e-08"
    # "With fewer days the thresholds stay the same or fall"
    rows = threshold_rows()
    for (_, _, e1, c1), (_, _, e2, c2) in zip(rows, rows[1:]):
        assert e1 <= e2 and (c1 is None or c1 <= c2)


def test_curby_fetch_starts_at_round_0():
    assert 'ap.add_argument("--first", type=int, default=0)' in text(HERE / "fetch_curby.py")
    assert "CURBy-Q from its first pulse (index 0, round 0, 2023-10-26)" in text(HERE / "CONVENTION_v3.txt")
