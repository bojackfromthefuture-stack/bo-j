"""Checks for the letter to the sender and CONVENTION_v3.txt: every fingerprint and number they state."""
import datetime as dt
import hashlib
import math
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
LETTER_DIR = HERE / "letter"
FILES = ["LETTER.md", "LICENSE.txt", "drawing-1.jpg", "drawing-2.jpg", "drawing-3.jpg"]
P = 2.0 ** -16


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sf(k, n):
    """P(K >= k) for K ~ Binomial(n, 2^-16)."""
    return 1.0 - sum(math.comb(n, j) * P ** j * (1 - P) ** (n - j) for j in range(k))


def smallest_k(n, threshold):
    k = 0
    while sf(k, n) > threshold:
        k += 1
    return k


def test_manifest_lists_exactly_the_files_with_their_fingerprints():
    lines = (LETTER_DIR / "MANIFEST.txt").read_text(encoding="ascii").splitlines()
    entries = [line.split("  ") for line in lines]
    assert [name for _, name in entries] == FILES
    for digest, name in entries:
        assert digest == sha256(LETTER_DIR / name), name
    assert sorted(p.name for p in LETTER_DIR.iterdir()) == sorted(FILES + ["MANIFEST.txt"])


def test_letter_value_in_convention_v3_is_the_manifest_fingerprint():
    v3 = (HERE / "CONVENTION_v3.txt").read_text(encoding="utf-8")
    assert re.search(r"LETTER = ([0-9a-f]{64})", v3).group(1) == sha256(LETTER_DIR / "MANIFEST.txt")


def test_text_files_are_lf_utf8():
    for name in ["LETTER.md", "LICENSE.txt", "MANIFEST.txt"]:
        data = (LETTER_DIR / name).read_bytes()
        assert b"\r" not in data and data.endswith(b"\n"), name
        data.decode("utf-8")
    assert b"\r" not in (HERE / "CONVENTION_v3.txt").read_bytes()


def test_drawings_carry_no_exif():
    for name in FILES[2:]:
        data = (LETTER_DIR / name).read_bytes()
        assert data[:2] == b"\xff\xd8"
        assert b"Exif\x00\x00" not in data[:65536], name


def test_rule_fingerprints_quoted_in_the_letter():
    text = (LETTER_DIR / "LETTER.md").read_text(encoding="utf-8")
    for name in ["CONVENTION_v1.txt", "CONVENTION_v2.txt"]:
        row = next(line for line in text.splitlines() if f"`{name}`" in line)
        assert re.search(r"`([0-9a-f]{64})`", row).group(1) == sha256(HERE / name)


def test_key_moment():
    t = dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc).timestamp()
    assert int(t * 1000) == 1893456000000
    genesis, period = 1692803367, 3
    assert (int(t) - genesis) % period == 0
    assert (int(t) - genesis) // period + 1 == 66884212


def test_day_counts_and_thresholds():
    nist = (dt.date(2029, 12, 31) - dt.date(2018, 7, 23)).days + 1
    assert nist == 4180 and nist + 281 == 4461
    assert round(4461 * P, 2) == 0.07
    for n in [3466, 3467, 4461, 8579, 8580]:
        ok = (smallest_k(n, 1.35e-3), smallest_k(n, 2.87e-7)) == (3, 5)
        assert ok == (3467 <= n <= 8579), n
    curby_restart_max = (dt.date(2029, 12, 31) - dt.date(2026, 12, 13)).days + 1
    assert nist + 281 + curby_restart_max < 8579
    assert f"{sf(3, 4461):.1e}" == "5.0e-05" and f"{sf(5, 4461):.1e}" == "1.1e-08"
