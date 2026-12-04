"""Checks that run_hardware.py's money safeguards stop before anything is sent.  python -m pytest test_run_hardware.py"""
import sys, types
import pytest
for _m in ("qiskit", "qiskit_aer", "qiskit_ibm_runtime"):   # the capsule experiments need these; chronopost does not
    pytest.importorskip(_m)
REAL_RUNTIME = sys.modules["qiskit_ibm_runtime"]
import run_hardware as RH  # noqa: E402
REAL_CHECK_VERSIONS = RH.check_versions


class FakeQRS:
    accounts = {"default": {}}
    account_instance = None
    instance_list = []
    constructed_with = []

    def __init__(self, instance=None):
        FakeQRS.constructed_with.append(instance)
        self._instance = instance or FakeQRS.account_instance

    @classmethod
    def saved_accounts(cls):
        return cls.accounts

    def active_account(self):
        return {"instance": self._instance}

    def instances(self):
        return FakeQRS.instance_list


@pytest.fixture(autouse=True)
def fake_runtime(monkeypatch):
    mod = types.ModuleType("qiskit_ibm_runtime")
    mod.QiskitRuntimeService = FakeQRS
    monkeypatch.setitem(sys.modules, "qiskit_ibm_runtime", mod)
    monkeypatch.setattr(RH, "check_versions", lambda: None)      # tested separately below
    FakeQRS.accounts, FakeQRS.account_instance, FakeQRS.instance_list = {"default": {}}, None, []
    FakeQRS.constructed_with = []


def test_no_saved_account():
    FakeQRS.accounts = {}
    with pytest.raises(SystemExit, match="No saved IBM account"):
        RH.connect()


def test_account_without_instance_is_refused():
    with pytest.raises(SystemExit, match="names no instance"):
        RH.connect()


def test_paid_instance_is_refused():
    FakeQRS.account_instance = "crn:paid"
    FakeQRS.instance_list = [{"crn": "crn:paid", "name": "mine", "plan": "Pay-As-You-Go", "pricing_type": "paid"}]
    with pytest.raises(SystemExit, match="not confirmed as the free Open Plan"):
        RH.connect()


def test_open_named_but_paid_pricing_is_refused():
    FakeQRS.account_instance = "crn:x"
    FakeQRS.instance_list = [{"crn": "crn:x", "name": "x", "plan": "Open", "pricing_type": "paid"}]
    with pytest.raises(SystemExit, match="not confirmed as the free Open Plan"):
        RH.connect()


def test_open_plan_is_accepted_and_pinned():
    FakeQRS.account_instance = "crn:open"
    FakeQRS.instance_list = [{"crn": "crn:open", "name": "free", "plan": "Open", "pricing_type": "free"}]
    service, info = RH.connect()
    assert info["plan"] == "Open" and FakeQRS.constructed_with[-1] == "crn:open"


def test_budget_and_ceiling():
    per_shot = 4e-4                                     # 0.4 ms per shot
    assert RH.budget(10_800) == RH.TEST_CEILING         # a large bonus allowance never lifts the 300 s ceiling
    assert RH.budget(200) == 140                        # free time left minus the 60 s margin
    assert RH.fit_null(RH.budget(600), per_shot) == RH.NULL_SHOTS   # 240 s projected, under 300
    small = RH.fit_null(60, per_shot)
    assert small is not None and RH.MIN_SHOTS <= small < RH.NULL_SHOTS
    assert RH.fit_null(10, per_shot) is None            # below the minimum: wait, don't run
    assert RH.fit_gap(10, per_shot, [0, 300]) is None
    m = RH.fit_gap(RH.TEST_CEILING, per_shot, [0, 300])
    assert m is not None and sum(RH.projected(2 * m, per_shot, g * 1e-6) for g in (0, 300)) <= RH.TEST_CEILING


def _usage(rem, consumed):
    class S:
        def usage(self): return {"usage_remaining_seconds": rem, "usage_consumed_seconds": consumed}
    return S()


def test_job_refused_above_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)
    with pytest.raises(SystemExit, match="above the limit"):
        RH.run_test(args, None, _usage(600, 2), "null", "X", [], est=301, meta={})     # over the 300 s ceiling
    with pytest.raises(SystemExit, match="above the limit"):
        RH.run_test(args, None, _usage(100, 2), "null", "X", [], est=50, meta={})      # over 100 - 60 margin


def test_one_test_per_window(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)
    RH.window_check(args, 2.0, "null")                  # empty ledger, only a cost check used: allowed
    with pytest.raises(SystemExit, match="more than a cost check"):
        RH.window_check(args, 45.0, "null")             # IBM shows other use in this window
    with pytest.raises(SystemExit, match="more than a cost check"):
        RH.window_check(args, float("nan"), "null")     # no usage figure: refuse
    t = datetime.now(timezone.utc) - timedelta(days=3)
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "status": "done", "utc": t.isoformat()}) + "\n")
    with pytest.raises(SystemExit, match="already sent"):
        RH.window_check(args, 2.0, "shortgap", 1)       # a test 3 days ago blocks the next
    old = datetime.now(timezone.utc) - timedelta(days=29)
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "status": "done", "utc": old.isoformat()}) + "\n")
    RH.window_check(args, 2.0, "shortgap", 1)           # 29 days later: allowed
    with pytest.raises(SystemExit, match="part 1 runs before part 2"):
        RH.window_check(args, 2.0, "shortgap", 2)
    (tmp_path / "ledger.jsonl").write_text("")
    with pytest.raises(SystemExit, match="null test runs first"):
        RH.window_check(args, 2.0, "shortgap", 1)
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "status": "sending", "utc": t.isoformat()}) + "\n")
    with pytest.raises(SystemExit, match="already sent"):
        RH.window_check(args, 2.0, "null")              # even an unconfirmed send counts


def test_same_qubits_for_every_circuit():
    from qiskit_ibm_runtime.fake_provider import FakeTorino
    import lab_null_test as N, short_gap_capsule as G
    (a, b), q = RH.compile_same_layout(FakeTorino(), [N.build("A"), N.build("B")])
    assert list(a.layout.final_index_layout()) == list(b.layout.final_index_layout()) == q
    circs, q2 = RH.compile_same_layout(FakeTorino(), [G.build(x, g) for g in (0, 300) for x in "AB"])
    assert len({tuple(c.layout.final_index_layout()) for c in circs}) == 1


@pytest.mark.parametrize("pricing", ["paygo", "trial", "subscription", "unknown", ""])
def test_only_free_pricing_passes(pricing):
    FakeQRS.account_instance = "crn:y"
    FakeQRS.instance_list = [{"crn": "crn:y", "name": "y", "plan": "Open", "pricing_type": pricing}]
    with pytest.raises(SystemExit, match="not confirmed as the free Open Plan"):
        RH.connect()


def test_rehearsal_cost_never_used_for_real_run(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    (tmp_path / "cost.json").write_text(json.dumps({"fake": True, "measured": False, "per_shot_seconds": 4e-4,
                                                     "backend": "fake_torino", "job_id": "x"}))
    with pytest.raises(SystemExit, match="not a measurement from a real chip"):
        RH.load_cost(types.SimpleNamespace(fake=False))
    (tmp_path / "cost.json").write_text(json.dumps({"fake": False, "measured": True, "per_shot_seconds": 3e-4,
                                                     "backend": "ibm_x", "job_id": "y"}))
    assert RH.load_cost(types.SimpleNamespace(fake=False))["backend"] == "ibm_x"


def test_pub_order_matches_sent_pubs():
    assert RH.pub_order("null", None, 30_000) == [(None, "A"), (None, "B")] * 3
    order = RH.pub_order("shortgap", 1, 20_000)
    assert order == [(0, "A"), (0, "B"), (0, "A"), (0, "B"), (300, "A"), (300, "B"), (300, "A"), (300, "B")]


def test_retrieve_refuses_unknown_or_finished_jobs(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False, file="job-x", instance=None)
    with pytest.raises(SystemExit, match="not a test job"):
        RH.mode_retrieve(args)
    (tmp_path / "ledger.jsonl").write_text(
        json.dumps({"kind": "null", "status": "sent", "job_id": "job-x", "meta": {}, "utc": "2026-12-03T00:00:00+00:00"}) + "\n" +
        json.dumps({"kind": "null", "status": "done", "job_id": "job-x", "utc": "2026-12-03T00:10:00+00:00"}) + "\n")
    with pytest.raises(SystemExit, match="already recorded"):
        RH.mode_retrieve(args)


def test_retrieve_rebuilds_the_record(tmp_path, monkeypatch):
    """A sent-but-unfinished null job is fetched and analysed exactly as an uninterrupted run would be."""
    import json
    from qiskit_ibm_runtime.fake_provider import FakeTorino
    import lab_null_test as N
    monkeypatch.setitem(sys.modules, "qiskit_ibm_runtime", REAL_RUNTIME)   # this test needs the real sampler
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    backend = FakeTorino()
    (ca, cb), q = RH.compile_same_layout(backend, [N.build("A"), N.build("B")])
    pubs, _ = RH.interleaved_pubs(ca, cb, 20_000)
    local_job = RH.sampler_for(backend, 60).run(pubs)                 # local simulator job, stands in for IBM's
    meta = dict(per_arm=20_000, qubits=q, cost_job_id="c", instance={"plan": "Open"}, cap=60, projected=50,
                backend="fake_torino", two_qubit_gates={"A": 2, "B": 2})
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "status": "sent", "job_id": "job-y", "meta": meta,
                                                       "utc": "2026-12-03T00:00:00+00:00"}) + "\n")

    class Svc:
        def job(self, job_id): return local_job
    monkeypatch.setattr(RH, "connect", lambda instance=None: (Svc(), {"plan": "Open"}))
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: 12.0)
    rec = RH.mode_retrieve(types.SimpleNamespace(fake=False, file="job-y", instance=None)) or json.loads(
        next(tmp_path.glob("null_*.json")).read_text())
    assert sum(sum(p["counts"].values()) for p in rec["pubs"]) == 40_000
    assert [p["arm"] for p in rec["pubs"]] == ["A", "B", "A", "B"]
    assert any(json.loads(l)["status"] == "done" for l in (tmp_path / "ledger.jsonl").read_text().splitlines())


class _Usage:
    def __init__(self, d):
        self.d = d

    def usage(self):
        return self.d


@pytest.mark.parametrize("fields, rem, used", [
    ({"usage_consumed_seconds": 30, "usage_remaining_seconds": 570}, 570, 30),
    ({"usage_consumed_ru": 0.5, "usage_remaining_ru": 9.5}, 570, 30),                     # RU only (1 RU = 60 s)
    ({"usage_consumed_seconds": 30, "usage_remaining_seconds": 570,                       # stale seconds, newer RU:
      "usage_consumed_ru": 2.0, "usage_remaining_ru": 8.0}, 480, 120),                    # the cautious values win
    ({"usage_consumed_seconds": 200}, 400, 200),                                          # no remainder reported
    ({}, 0, None),                                                                        # nothing reported: 0 s left
])
def test_usage_is_cautious(fields, rem, used):
    r, c = RH.usage(_Usage(fields))
    assert r == pytest.approx(rem)
    assert (c != c) if used is None else c == pytest.approx(used)


def test_versions_must_match_the_pins(monkeypatch):
    from importlib import metadata
    have = dict(RH.PINNED)
    monkeypatch.setattr(metadata, "version", lambda pkg: have[pkg])
    REAL_CHECK_VERSIONS()                                    # exact pins: passes
    have["qiskit-ibm-runtime"] = "0.53.0"
    with pytest.raises(SystemExit, match="Nothing was sent"):
        REAL_CHECK_VERSIONS()                                # any other version stops a real run


def test_connect_checks_versions_first(monkeypatch):
    called = []
    monkeypatch.setattr(RH, "check_versions", lambda: called.append(1) or sys.exit("STOP: versions"))
    with pytest.raises(SystemExit, match="versions"):
        RH.connect("crn:open")
    assert called == [1]
