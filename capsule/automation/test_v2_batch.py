"""Tests for automation/v2_batch.py and the batch pipeline. Run: python -m pytest capsule/automation -q"""
import json
from datetime import date, timedelta

import pytest

pytest.importorskip("numpy")
pytest.importorskip("scipy")
import v2_batch as vb  # noqa: E402
import header_inbox as h  # noqa: E402


def _record(tmp_path, batches=()):
    p = tmp_path / "v2_scored.json"
    p.write_text(json.dumps({"note": "test", "run4": {"first": "2018-07-23", "last": "2026-12-02", "N": 2998, "K": 0},
                             "batches": [{"batch": b, "first": "x", "last": "y", "N": 80, "K": 0} for b in batches]}))
    return p


def test_next_batch_and_due(tmp_path):
    r = _record(tmp_path)
    assert vb.next_batch(r, today=date(2027, 2, 28)) == {"batch": "F1", "first": "2026-12-03",
                                                         "last": "2027-02-28", "due": False}
    assert vb.next_batch(r, today=date(2027, 3, 1))["due"] is True
    r2 = _record(tmp_path, ["F1"])
    n = vb.next_batch(r2, today=date(2027, 6, 1))
    assert (n["batch"], n["first"], n["last"], n["due"]) == ("F2", "2027-03-01", "2027-05-31", True)


def test_curby_decision():
    assert vb.curby_decision(date(2025, 8, 22), "2026-12-03") == 0
    assert vb.curby_decision(date(2026, 12, 3), "2026-12-03") == vb.NEEDS_HUMAN
    assert vb.curby_decision(date(2027, 1, 9), "2026-12-03") == vb.NEEDS_HUMAN
    assert vb.curby_decision(None, "2026-12-03") == vb.UNREACHABLE


def _nist_file(tmp_path, name, drop=None):
    first, last = h.batch_range(name)
    recs, d = [], first
    while d <= last:
        if d != drop:
            recs.append({"day": d.isoformat(), "timeStamp": f"{d}T00:00:00.000Z", "outputValue": "ab" * 64})
        d += timedelta(days=1)
    p = tmp_path / f"nist_{name}.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in recs))
    (tmp_path / f"nist_{name}.jsonl.range").write_text(json.dumps({"first": first.isoformat(),
                                                                   "last": last.isoformat()}))
    return p, last


def test_check_file(tmp_path):
    p, _ = _nist_file(tmp_path, "F1")
    assert vb.check_file(str(p)) == (88, 88, 0)
    assert vb.plausible(88, 88, 0)
    bad, _ = _nist_file(tmp_path, "F2", drop=date(2027, 4, 1))
    with pytest.raises(SystemExit):
        vb.check_file(str(bad))


def test_pipeline_scores_once_and_records(tmp_path):
    rec = _record(tmp_path)
    results = tmp_path / "RESULTS.md"
    results.write_text("# Results\n\n## Forward batches: clarification\n\ntext\n\n## Reproduce\n\nsteps\n")
    nist, last = _nist_file(tmp_path, "F1")
    out = tmp_path / "F1.json"
    h.score_batch("F1", str(nist), "-", today=last + timedelta(days=1), record_path=str(rec), json_out=str(out))
    s = json.loads(out.read_text())
    assert (s["batch"], s["N"], s["level"], s["pooled"]["N"], s["pooled"]["batches"]) == ("F1", 88, s["level"], 3086, ["F1"])
    assert s["level"] in ("null", "evidence", "candidate")
    vb.record(str(out), record_path=str(rec), results_path=str(results))
    r = json.loads(rec.read_text())
    assert [b["batch"] for b in r["batches"]] == ["F1"] and r["batches"][0]["N"] == 88
    text = results.read_text()
    assert text.index("## Forward batch F1") < text.index("## Reproduce")
    assert text.index("## Forward batches: clarification") < text.index("## Forward batch F1")
    with pytest.raises(SystemExit):                       # recording the same batch twice is refused
        vb.record(str(out), record_path=str(rec), results_path=str(results))
    with pytest.raises(SystemExit):                       # and scoring it again is refused
        h.score_batch("F1", str(nist), "-", today=last + timedelta(days=1), record_path=str(rec))


def test_record_refuses_out_of_order(tmp_path):
    rec = _record(tmp_path)
    results = tmp_path / "RESULTS.md"
    results.write_text("## Reproduce\n")
    s = tmp_path / "F2.json"
    s.write_text(json.dumps({"batch": "F2", "first": "2027-03-01", "last": "2027-05-31", "N": 92, "K": 0}))
    with pytest.raises(SystemExit):
        vb.record(str(s), record_path=str(rec), results_path=str(results))


def test_results_section_wording():
    s = {"batch": "F1", "first": "2026-12-03", "last": "2027-02-28", "N": 88, "K": 1, "p": 1.34e-3, "z": 0.1,
         "level": "evidence", "sources": [{"source": "NIST-beacon-2.0", "N": 88, "K": 1, "p": 1.34e-3, "z": 0.1}],
         "controls": {"K_mean": 0.0, "K_share": 1.0, "z_mean": 0.0, "z_sd": 1.0, "z_share": 0.5},
         "pooled": {"N": 3086, "K": 1, "p": 0.046, "batches": ["F1"]}}
    t = vb.results_section(s)
    assert "3σ evidence" in t and "| NIST-beacon-2.0 | 88 | 1 |" in t and "run 4 and F1" in t


def test_all_404_batch_is_not_plausible(tmp_path):
    first, last = h.batch_range("F1")
    recs, d = [], first
    while d <= last:                       # what an API change would produce: every day 404 -> no header
        recs.append({"day": d.isoformat(), "noHeader": True, "returned": None})
        d += timedelta(days=1)
    p = tmp_path / "nist_F1.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in recs))
    (tmp_path / "nist_F1.jsonl.range").write_text(json.dumps({"first": first.isoformat(), "last": last.isoformat()}))
    n, w, nothing = vb.check_file(str(p))
    assert (n, w, nothing) == (88, 0, 88) and not vb.plausible(n, w, nothing)
    assert not vb.plausible(88, 87, 1)          # even one day with no answer at all stops for a person
    assert not vb.plausible(88, 43, 0)          # fewer than half the days with a header
    assert vb.plausible(88, 44, 0)              # an outage (the beacon answered with another day's pulse) is fine


def test_record_layout_is_one_line_per_batch(tmp_path):
    rec = _record(tmp_path)
    r = json.loads(rec.read_text())
    r["batches"].append({"batch": "F1", "first": "2026-12-03", "last": "2027-02-28", "N": 88, "K": 0})
    text = vb.dump_record(r)
    assert json.loads(text) == r
    assert '    {"batch": "F1", "first": "2026-12-03", "last": "2027-02-28", "N": 88, "K": 0}' in text.splitlines()


def test_manual_batch_scoring_refuses_implausible_data(tmp_path):
    first, last = h.batch_range("F1")
    recs, d = [], first
    while d <= last:
        recs.append({"day": d.isoformat(), "noHeader": True, "returned": None})
        d += timedelta(days=1)
    p = tmp_path / "nist_F1.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in recs))
    (tmp_path / "nist_F1.jsonl.range").write_text(json.dumps({"first": first.isoformat(), "last": last.isoformat()}))
    rec = _record(tmp_path)
    with pytest.raises(SystemExit, match="Nothing was scored"):
        h.score_batch("F1", str(p), "-", today=last + timedelta(days=1), record_path=str(rec))
    assert not (tmp_path / "nist_F1.jsonl.scored").exists()          # refused before the once-only marker


def test_void_lets_the_next_batch_go_ahead_and_is_left_out_of_pooling(tmp_path):
    rec = _record(tmp_path)
    results = tmp_path / "RESULTS.md"
    results.write_text("# Results\n\n## Reproduce\n")
    with pytest.raises(SystemExit):
        vb.void("F1", "short", record_path=str(rec), results_path=str(results), checker=lambda n: None)      # a real reason is required
    with pytest.raises(SystemExit):
        vb.void("F2", "run failed after the claim", record_path=str(rec), results_path=str(results), checker=lambda n: None)  # order
    vb.void("F1", "run failed after the claim; scoring log incomplete", record_path=str(rec), results_path=str(results),
            checker=lambda n: None)
    r = json.loads(rec.read_text())
    assert r["batches"][0]["void"] is True and r["batches"][0]["batch"] == "F1"
    assert "## Forward batch F1: 2026-12-03 to 2027-02-28 (void)" in results.read_text()
    assert vb.next_batch(rec, today=date(2027, 6, 1))["batch"] == "F2"
    nist, last = _nist_file(tmp_path, "F2")
    out = tmp_path / "F2.json"
    h.score_batch("F2", str(nist), "-", today=last + timedelta(days=1), record_path=str(rec), json_out=str(out))
    s = json.loads(out.read_text())
    assert s["pooled"]["N"] == 2998 + 92 and s["pooled"]["batches"] == ["F2"]   # F1 contributes nothing
    with pytest.raises(SystemExit):
        vb.void("F1", "again, which must be refused", record_path=str(rec), results_path=str(results), checker=lambda n: None)


def test_a_batch_with_a_result_cannot_be_voided(tmp_path):
    rec = _record(tmp_path)
    results = tmp_path / "RESULTS.md"
    results.write_text("## Reproduce\n")
    with pytest.raises(SystemExit, match="cannot be voided"):
        vb.void("F1", "result looked unwelcome, which must be refused", record_path=str(rec),
                results_path=str(results), checker=lambda n: "issue #7 says F1 was scored")
    def down(n):
        raise OSError("network unreachable")
    with pytest.raises(SystemExit, match="nothing was voided"):
        vb.void("F1", "run failed after the claim", record_path=str(rec), results_path=str(results), checker=down)
    assert json.loads(rec.read_text())["batches"] == []


def test_log_shows_result():
    crash = "=== F1: 2026-12-03 to 2027-02-28 (forward batch 1, SCHEDULE_v2.txt)\nTraceback (most recent call last):\n  json.decoder.JSONDecodeError: Expecting value\n"
    assert not vb.log_shows_result(crash) and not vb.log_shows_result("")
    assert not vb.log_shows_result("Traceback (most recent call last):\nJSONDecodeError: Expecting value\n")
    assert vb.log_shows_result("[NIST-beacon-2.0] headers N = 88: full matches K = 0")
    assert vb.log_shows_result("=== all v2 days scored so far (run 4 and F1): N = 3,086, K = 0")
