"""Tests for header_inbox.py (CONVENTION_v2.txt). Run: python -m pytest test_header_inbox.py -q"""
import hashlib, os
import pytest

pytest.importorskip("numpy")
pytest.importorskip("scipy")
import header_inbox as h  # noqa: E402  (needs numpy and scipy)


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


def test_batch_ranges_follow_the_schedule():
    from datetime import date
    assert h.batch_range("F1") == (date(2026, 12, 3), date(2027, 2, 28))
    assert h.batch_range("F2") == (date(2027, 3, 1), date(2027, 5, 31))
    assert h.batch_range("F4") == (date(2027, 9, 1), date(2027, 11, 30))
    assert h.batch_range("F5") == (date(2027, 12, 1), date(2028, 2, 29))      # leap year
    days, prev = 0, h.batch_range("F1")[1]
    for k in range(2, 14):                                                    # contiguous, no overlap
        a, b = h.batch_range(f"F{k}")
        assert (a - prev).days == 1
        prev = b
    with pytest.raises(ValueError):
        h.batch_range("F0")


def _batch_files(tmp_path, name, scored=()):
    import json
    from datetime import timedelta
    first, last = h.batch_range(name)
    recs, d = [], first
    while d <= last:
        recs.append(dict(rec(f"{d}T00:00:00.000Z", b"\x12\x34"), day=d.isoformat()))
        d += timedelta(days=1)
    nist = tmp_path / f"nist_{name}.jsonl"
    nist.write_text("".join(json.dumps(r) + "\n" for r in recs))
    (tmp_path / f"nist_{name}.jsonl.range").write_text(json.dumps({"first": first.isoformat(), "last": last.isoformat()}))
    record = tmp_path / "v2_scored.json"
    record.write_text(json.dumps({"run4": {"N": 2998, "K": 0}, "batches": [{"batch": b, "N": 80, "K": 0} for b in scored]}))
    return str(nist), str(record), last


def test_batch_scoring_rules(tmp_path):
    from datetime import timedelta
    nist, record, last = _batch_files(tmp_path, "F1")
    with pytest.raises(SystemExit):                                           # too early
        h.score_batch("F1", nist, "-", today=last, record_path=record)
    with pytest.raises(SystemExit):                                           # out of order
        h.score_batch("F2", nist, "-", today=last + timedelta(days=200), record_path=record)
    r = h.score_batch("F1", nist, "-", today=last + timedelta(days=1), record_path=record)
    assert r["N"] == 88
    with pytest.raises(SystemExit):                                           # second time, same file
        h.score_batch("F1", nist, "-", today=last + timedelta(days=1), record_path=record)


def test_batch_already_in_record_is_refused(tmp_path):
    from datetime import timedelta
    nist, record, last = _batch_files(tmp_path, "F1", scored=["F1"])
    with pytest.raises(SystemExit):
        h.score_batch("F1", nist, "-", today=last + timedelta(days=1), record_path=record)


def test_batch_curby_days_outside_the_batch_are_ignored(tmp_path):
    import json
    from datetime import timedelta
    nist, record, last = _batch_files(tmp_path, "F1")
    c = tmp_path / "c.jsonl"
    c.write_text(json.dumps(rec("2025-08-01T00:00:00.000Z", b"\x00\x01")) + "\n" +
                 json.dumps(rec("2027-01-05T10:00:00.000Z", b"\x00\x02")) + "\n")
    r = h.score_batch("F1", nist, str(c), today=last + timedelta(days=1), record_path=record)
    assert [row[0] for row in r["rows"]] == ["NIST-beacon-2.0", "CURBy-Q"] and r["rows"][1][3] == 1
