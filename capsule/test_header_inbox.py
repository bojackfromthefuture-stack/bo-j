"""Tests for header_inbox.py (CONVENTION_v2.txt). Run: python -m pytest test_header_inbox.py -q"""
import hashlib, os
import pytest
import header_inbox as h


def rec(ts, first_two_bytes, rest=b"\x00" * 62):
    return {"timeStamp": ts, "outputValue": (first_two_bytes + rest).hex()}


def test_target_is_first_16_bits_of_sha512():
    d = hashlib.sha512(b"ENTANGLEMENT-TIME-CAPSULE/v2|NIST-beacon-2.0|2026-12-03").digest()
    assert h.target("NIST-beacon-2.0", "2026-12-03") == (d[0] << 8) | d[1]
    assert h.target("NIST-beacon-2.0", "2026-12-03") != h.target("CURBy-Q", "2026-12-03")


def test_header_is_msb_first_and_needs_512_bits():
    assert h.header((b"\x80\x01" + bytes(62)).hex()) == 0x8001
    with pytest.raises(ValueError):
        h.header(bytes(63).hex())


def test_earliest_pulse_of_each_utc_day_is_used():
    recs = [rec("2026-01-01T00:01:00.000Z", b"\x00\x02"),
            rec("2026-01-01T00:00:00.000Z", b"\x00\x01"),
            rec("2025-12-31T23:59:00.000Z", b"\x00\x09"),       # previous day
            rec("2026-01-01T03:00:00+02:00", b"\x00\x07"),       # 01:00 UTC, still later than 00:00
            {"day": "2026-01-02", "noHeader": True}]
    got = h.daily_headers(recs)
    assert got == {"2026-01-01": 1, "2025-12-31": 9}


def test_counts_full_and_bit_matches():
    t = h.target("X", "d1")
    hdrs = {"d1": t, "d2": h.target("X", "d2") ^ 0b111}           # one exact, one with 3 bits wrong
    K, M, N = h.counts(hdrs, "X")
    assert (K, M, N) == (1, 16 + 13, 2)


def test_null_p_and_planted_signal():
    p0, _ = h.stats(0, 8 * 1000, 1000)
    assert p0 == 1.0
    r = h.analyse(h.simulate(n_days=2000, filled=4, seed=3), n_controls=20)
    assert r["K"] >= 4 and r["p"] < 2.87e-7
    assert r["ctrl_K_mean"] < 1


def test_controls_are_fresh_salts(monkeypatch):
    seen = []
    real = os.urandom
    monkeypatch.setattr(h.os, "urandom", lambda n: seen.append(n) or real(n))
    h.analyse(h.simulate(n_days=50), n_controls=7)
    assert seen == [16] * 7


def test_incomplete_or_wrong_daily_file_is_refused(tmp_path):
    import json
    path = tmp_path / "d.jsonl"
    (tmp_path / "d.jsonl.range").write_text(json.dumps({"first": "2024-01-01", "last": "2024-01-03"}))
    good = [dict(rec("2024-01-01T00:00:00.000Z", b"\x00\x01"), day="2024-01-01"),
            {"day": "2024-01-02", "noHeader": True},
            dict(rec("2024-01-03T00:00:00.000Z", b"\x00\x03"), day="2024-01-03")]
    h.check_complete(str(path), good)                                    # passes
    with pytest.raises(SystemExit):
        h.check_complete(str(path), good[:2])                            # a day missing
    with pytest.raises(SystemExit):
        h.check_complete(str(path), good + [good[0]])                    # a day twice
    bad = [dict(good[0], timeStamp="2023-12-31T23:59:00.000Z")] + good[1:]
    with pytest.raises(SystemExit):
        h.check_complete(str(path), bad)                                 # pulse from another day
