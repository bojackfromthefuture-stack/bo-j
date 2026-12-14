"""Checks for the letter to the sender and CONVENTION_v3.txt: fingerprints, the worked example, the key
moment and the threshold arithmetic. Standard library only."""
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
def v3_key(n2030, d2030, b2030):
    s = "ENTANGLEMENT-TIME-CAPSULE/v3-key|NIST=" + n2030 + "|drand=" + d2030 + "|bitcoin=" + b2030
    return hashlib.sha512(s.encode("utf-8")).hexdigest()


def v3_target(key, letter, source, day):
    s = "ENTANGLEMENT-TIME-CAPSULE/v3|" + key + "|" + letter + "|" + source + "|" + day
    return int.from_bytes(hashlib.sha512(s.encode("utf-8")).digest()[:2], "big")


EXAMPLE_N = hashlib.sha512("made-up NIST 2030".encode("utf-8")).hexdigest().upper()
EXAMPLE_D = hashlib.sha256("made-up drand 2030".encode("utf-8")).hexdigest()
EXAMPLE_B = hashlib.sha256("made-up bitcoin 2030".encode("utf-8")).hexdigest()
CASES = [("all three values", EXAMPLE_N, EXAMPLE_D),
         ("N2030 = none", "none", EXAMPLE_D),
         ("D2030 = none", EXAMPLE_N, "none"),
         ("both = none", "none", "none")]
COLUMNS = [("NIST-beacon-2.0", "2018-07-23"), ("NIST-beacon-2.0", "2029-12-31"), ("CURBy-Q", "2025-08-22")]


def vector_lines(letter):
    lines = ["   case               KEY begins          NIST 2018-07-23  NIST 2029-12-31  CURBy-Q 2025-08-22"]
    for name, n, d in CASES:
        key = v3_key(n, d, EXAMPLE_B)
        t = [f"{v3_target(key, letter, src, day):04x}" for src, day in COLUMNS]
        lines.append(f"   {name:<18} {key[:16]}... {t[0]:<16} {t[1]:<16} {t[2]}")
    return lines


def letter_value():
    return sha256(LETTER_DIR / "MANIFEST.txt")


# ---- binomial ----
def sf(k, n):
    """P(K >= k) for K ~ Binomial(n, 2^-16)."""
    return 1.0 - sum(math.comb(n, j) * P ** j * (1 - P) ** (n - j) for j in range(k))


def smallest_k(n, threshold):
    k = 0
    while sf(k, n) > threshold:
        k += 1
    return k


def jpeg_markers(data):
    assert data[:2] == b"\xff\xd8"
    i, out = 2, []
    while True:
        assert data[i] == 0xFF
        m = data[i + 1]
        out.append(m)
        if m == 0xDA:
            return out
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")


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
    v3 = text(HERE / "CONVENTION_v3.txt")
    for line in vector_lines(letter_value()):
        assert line in v3.splitlines(), line


def test_letter_and_v3_agree_on_the_key_strings():
    letter = text(LETTER_DIR / "LETTER.md")
    v3 = text(HERE / "CONVENTION_v3.txt")
    for s in ["ENTANGLEMENT-TIME-CAPSULE/v3-key|NIST=", "|drand=", "|bitcoin=", "ENTANGLEMENT-TIME-CAPSULE/v3|",
              CHAIN_HASH, "66884212", "1893456000000", "CONVENTION_v3.txt"]:
        assert s in letter, s
    for s in ["ENTANGLEMENT-TIME-CAPSULE/v3-key|NIST=", '"|drand="', '"|bitcoin="', CHAIN_HASH, "66884212",
              "1893456000000", "1893456000", "1692803367"]:
        assert s in v3, s


def test_text_files_are_lf_utf8():
    for path in [LETTER_DIR / "LETTER.md", LETTER_DIR / "LICENSE.txt", LETTER_DIR / "MANIFEST.txt",
                 HERE / "CONVENTION_v3.txt"]:
        data = path.read_bytes()
        assert b"\r" not in data and data.endswith(b"\n"), path.name
        data.decode("utf-8")


def test_drawings_carry_no_metadata_segments():
    allowed = {0xE0, 0xE2, 0xDB, 0xC0, 0xC2, 0xC4, 0xDD, 0xDA}  # JFIF, ICC, tables, frame, scan
    for name in FILES[2:]:
        markers = jpeg_markers((LETTER_DIR / name).read_bytes())
        assert set(markers) <= allowed, (name, [hex(m) for m in markers])


def test_rule_fingerprints_quoted_in_the_letter():
    letter = text(LETTER_DIR / "LETTER.md")
    for name in ["CONVENTION_v1.txt", "CONVENTION_v2.txt"]:
        row = next(line for line in letter.splitlines() if f"`{name}`" in line)
        assert re.search(r"`([0-9a-f]{64})`", row).group(1) == sha256(HERE / name)


def test_key_moment():
    t = dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc).timestamp()
    assert int(t * 1000) == 1893456000000 and int(t) == 1893456000
    genesis, period = 1692803367, 3
    assert (int(t) - genesis) % period == 0
    assert (int(t) - genesis) // period + 1 == 66884212


def test_day_counts_and_thresholds():
    nist = (dt.date(2029, 12, 31) - dt.date(2018, 7, 23)).days + 1
    assert nist == 4180 and nist + 281 == 4461
    assert 2717 + (nist - 3055) + 281 == 4123          # "about 4,100 if NIST has no further outages"
    assert round(4461 * P, 2) == 0.07
    for n in [3466, 3467, 4123, 4461, 8579, 8580]:
        ok = (smallest_k(n, 1.35e-3), smallest_k(n, 2.87e-7)) == (3, 5)
        assert ok == (3467 <= n <= 8579), n
    curby_restart_max = (dt.date(2029, 12, 31) - dt.date(2026, 12, 13)).days + 1
    assert nist + 281 + curby_restart_max < 8579
    assert f"{sf(3, 4461):.1e}" == "5.0e-05" and f"{sf(5, 4461):.1e}" == "1.1e-08"
