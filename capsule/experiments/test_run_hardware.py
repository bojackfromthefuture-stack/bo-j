"""Checks that run_hardware.py's money safeguards stop before anything is sent.  python -m pytest test_run_hardware.py"""
import os, sys, types
import pytest
for _m in ("qiskit", "qiskit_aer", "qiskit_ibm_runtime"):   # the capsule experiments need these; chronopost does not
    pytest.importorskip(_m)
REAL_RUNTIME = sys.modules["qiskit_ibm_runtime"]
import run_hardware as RH  # noqa: E402
REAL_CHECK_VERSIONS = RH.check_versions


KEY = "k3y-For-Tests-0123456789abcdefghijklmnopqrs"   # stands in for a 44-character API key


def crn(x):
    return RH.CRN_PREFIX + f"us-east:a/acct:{x}::"


class FakeQRS:
    accounts = {}
    instance_list = []
    constructed_with = []
    raise_with = None

    def __init__(self, channel=None, token=None, instance=None, **kw):
        assert not kw, kw
        FakeQRS.constructed_with.append((channel, token, instance))
        if FakeQRS.raise_with:
            raise ValueError(FakeQRS.raise_with)

    @classmethod
    def saved_accounts(cls):
        return cls.accounts

    def instances(self):
        return FakeQRS.instance_list


@pytest.fixture(autouse=True)
def fake_runtime(monkeypatch):
    mod = types.ModuleType("qiskit_ibm_runtime")
    mod.QiskitRuntimeService = FakeQRS
    monkeypatch.setitem(sys.modules, "qiskit_ibm_runtime", mod)
    monkeypatch.setattr(RH, "check_versions", lambda: None)      # tested separately below
    FakeQRS.accounts, FakeQRS.instance_list, FakeQRS.constructed_with, FakeQRS.raise_with = {}, [], [], None
    monkeypatch.setattr(RH, "_RUN", {"sending": None, "attempt": None, "sent": [], "result": None, "file": None})
    import getpass, builtins
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": KEY)
    monkeypatch.setattr(builtins, "input", lambda prompt="": crn("typed"))
    import os
    for k in [k for k in os.environ if k.upper() in set(RH.RISKY_ENV) | set(RH.SDK_ENV) | set(RH.PROXY_ENV) |
              {"QISKIT_IBM_RUNTIME_LOG_LEVEL"} or k.upper().startswith(RH.SDK_SERVICES)]:
        monkeypatch.delenv(k, raising=False)


def test_key_is_passed_to_ibm_and_never_written(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "free", "plan": "open", "pricing_type": "free"}]
    service, info = RH.connect()
    assert FakeQRS.constructed_with == [("ibm_quantum_platform", KEY, crn("typed"))]   # one service, explicit key
    assert info["plan"] == "open" and list(tmp_path.iterdir()) == []                  # nothing saved anywhere


def test_key_never_printed(capsys):
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "free", "plan": "open", "pricing_type": "free"}]
    RH.connect()
    FakeQRS.raise_with = f"bad key {KEY} for instance"
    with pytest.raises(SystemExit) as e:
        RH.connect()
    out = capsys.readouterr()
    assert KEY not in out.out + out.err + str(e.value) and "<key>" in str(e.value)


def test_saved_account_is_never_used_and_is_reported(tmp_path, monkeypatch, capsys):
    f = tmp_path / "qiskit-ibm.json"
    monkeypatch.setattr(RH, "SAVED_ACCOUNTS", str(f))
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "free", "plan": "open", "pricing_type": "free"}]
    RH.connect()
    assert "plain" not in capsys.readouterr().out and not f.exists()       # no file: no warning, none created
    f.write_text('{"default-ibm-quantum-platform": {"token": "old"}}')
    RH.connect()
    assert "plain" in capsys.readouterr().out and FakeQRS.constructed_with[-1][1] == KEY


@pytest.mark.parametrize("var,val", [("IAM_URL", "https://example.com"), ("QISKIT_IBM_RUNTIME_LOG_FILE", "log.txt"),
                                     ("QISKIT_FUNCTIONS_EXPERIMENTAL", "1"), ("QISKIT_IBM_TOKEN", "x"),
                                     ("QISKIT_IBM_RUNTIME_LOG_LEVEL", "debug"),
                                     ("GLOBAL_CATALOG_URL", "https://example.com"), ("GLOBAL_SEARCH_URL", "x"),
                                     ("GLOBAL_CATALOG_DISABLE_SSL", "true"), ("RESOURCE_CONTROLLER_URL", "x"),
                                     ("IBM_CREDENTIALS_FILE", "c.env"), ("VCAP_SERVICES", "{}"),
                                     ("REQUESTS_CA_BUNDLE", "ca.pem"), ("CURL_CA_BUNDLE", "ca.pem"),
                                     ("SSLKEYLOGFILE", "keys.txt"), ("requests_ca_bundle", "ca.pem"),
                                     ("sslkeylogfile", "keys.txt")])
def test_risky_environment_stops_before_the_key_is_asked(monkeypatch, var, val):
    monkeypatch.setenv(var, val)
    import getpass
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": pytest.fail("the key was asked for"))
    with pytest.raises(SystemExit, match=var.upper() if var.islower() else var):
        RH.connect()
    assert FakeQRS.constructed_with == []


def test_window_that_cannot_hide_input_is_refused(monkeypatch):
    import getpass, warnings

    def echoing(prompt=""):
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning)
        return KEY
    monkeypatch.setattr(getpass, "getpass", echoing)
    with pytest.raises(SystemExit, match="cannot hide"):
        RH.connect()
    assert FakeQRS.constructed_with == []


@pytest.mark.parametrize("bad", ["", "my key with spaces", 'k"ey', "k\\ey", "kéy", "key/plus+"])
def test_empty_spaced_or_odd_key_is_refused(monkeypatch, bad):
    import getpass
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": bad)
    with pytest.raises(SystemExit, match="not an IBM API key"):
        RH.connect()
    assert FakeQRS.constructed_with == []


@pytest.mark.parametrize("bad", ["open-1", "crn:v1:staging:public:quantum-computing:us-east:a/x:y::",
                                 "crn:v1:bluemix:public:other-service:us-east:a/x:y::",
                                 "crn:v1:bluemix:public:quantum-computing:eu-de:a/x:y::",
                                 "crn:v1:bluemix:public:quantum-computing:evil.example#:a/x:y::",
                                 "crn:v1:bluemix:public:quantum-computing:us-east:a/x:y::extra",
                                 "crn:v1:bluemix:public:quantum-computing:us-east:a/x:y/../z::"])
def test_only_a_public_us_east_quantum_crn_is_accepted(bad):
    with pytest.raises(SystemExit, match="not an Open Plan instance CRN"):
        RH.connect(bad)
    assert FakeQRS.constructed_with == []


def test_key_pasted_at_the_crn_prompt_is_flagged(monkeypatch):
    import builtins
    monkeypatch.setattr(builtins, "input", lambda prompt="": KEY)
    with pytest.raises(SystemExit) as e:
        RH.connect()
    assert "delete that key" in str(e.value) and KEY not in str(e.value)


def test_ibm_refusal_stops_cleanly():
    FakeQRS.raise_with = "The given API token is associated with an account that does not have access"
    with pytest.raises(SystemExit, match="did not accept"):
        RH.connect()


def test_paid_instance_is_refused():
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "mine", "plan": "Pay-As-You-Go", "pricing_type": "paid"}]
    with pytest.raises(SystemExit, match="not confirmed as the free Open Plan"):
        RH.connect()


def test_open_named_but_paid_pricing_is_refused():
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "x", "plan": "Open", "pricing_type": "paid"}]
    with pytest.raises(SystemExit, match="not confirmed as the free Open Plan"):
        RH.connect()


def test_open_plan_is_accepted_and_pinned():
    FakeQRS.instance_list = [{"crn": crn("other"), "name": "paid", "plan": "Standard", "pricing_type": "paygo"},
                             {"crn": crn("open"), "name": "free", "plan": "Open", "pricing_type": "free"}]
    service, info = RH.connect(crn("open"))
    assert info["plan"] == "Open" and FakeQRS.constructed_with[-1][2] == crn("open")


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
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "status": "sending", "utc": t.isoformat()}) + "\n" +
                                           json.dumps({"kind": "null", "status": "done", "utc": t.isoformat()}) + "\n")
    with pytest.raises(SystemExit, match="already sent"):
        RH.window_check(args, 2.0, "shortgap", 1)       # a test 3 days ago blocks the next
    old = datetime.now(timezone.utc) - timedelta(days=29)
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "status": "sending", "utc": old.isoformat()}) + "\n" +
                                           json.dumps({"kind": "null", "status": "done", "utc": old.isoformat()}) + "\n")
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
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "y", "plan": "Open", "pricing_type": pricing}]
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
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "cost", "status": "done", "job_id": "y"}) + "\n")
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
    with pytest.raises(SystemExit, match="already resolved"):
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
    local_job.result()                                                 # finished, as IBM's would be at retrieve time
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


class _Job:
    def __init__(self, ru=None, seconds=None):
        self.ru, self.s = ru, seconds

    def usage(self, resource_units=False):
        return self.ru if resource_units else (self.s or 0)

    def metrics(self):
        return {"usage": {"quantum_seconds": self.s} if self.s else {}}


@pytest.mark.parametrize("ru, seconds, expected", [
    (0.05, None, 3.0),          # RU only: 0.05 RU = 3 s
    (None, 2.0, 2.0),           # old seconds field only
    (0.05, 2.0, 3.0),           # both: the larger, which can only lower the shot count
    (None, None, None),         # neither: NaN, and the caller stops
])
def test_job_seconds_reads_ru_cautiously(ru, seconds, expected):
    v = RH.job_seconds(_Job(ru, seconds), wait=False)
    assert (v != v) if expected is None else v == pytest.approx(expected)


def test_job_seconds_waits_for_ru_when_seconds_come_first(monkeypatch):
    monkeypatch.setattr(RH.time, "sleep", lambda s: None)
    class Late(_Job):
        polls = 0
        def usage(self, resource_units=False):
            Late.polls += 1
            return 0.05 if resource_units and Late.polls >= 3 else 0      # RU final only on the third poll
    assert RH.job_seconds(Late(None, 2.0), wait=True) == pytest.approx(3.0)
    class Never(_Job):
        def usage(self, resource_units=False):
            return 0
    assert RH.job_seconds(Never(None, 2.0), wait=True) == pytest.approx(2.0)   # only seconds ever: used


def test_completed_tests_are_never_repeated_and_failed_null_is_retried(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    path = RH.ledger_path(args)

    def write(*entries):
        with open(path, "w") as f:
            f.write("".join(json.dumps(dict(e, utc=old)) + "\n" for e in entries))

    write({"kind": "null", "status": "failed"})                 # a null test with no data: retried, gaps wait
    RH.window_check(args, 0.0, "null")
    with pytest.raises(SystemExit, match="null test runs first"):
        RH.window_check(args, 0.0, "shortgap", part=1)
    write({"kind": "null", "status": "done"})                   # completed: never sent again
    with pytest.raises(SystemExit, match="never repeated"):
        RH.window_check(args, 0.0, "null")
    RH.window_check(args, 0.0, "shortgap", part=1)
    write({"kind": "null", "status": "done"}, {"kind": "shortgap", "part": 1, "status": "done"})
    with pytest.raises(SystemExit, match="never repeated"):
        RH.window_check(args, 0.0, "shortgap", part=1)
    RH.window_check(args, 0.0, "shortgap", part=2)


def test_arms_have_the_same_operations_in_the_same_order():
    from qiskit_ibm_runtime.fake_provider import FakeTorino
    import lab_null_test as N
    import short_gap_capsule as G
    backend = FakeTorino()
    for pair in ([N.build("A"), N.build("B")], [G.build("A", 100), G.build("B", 100)]):
        (ca, cb), _ = RH.compile_same_layout(backend, pair)
        seq = [[i.operation.name for i in c.data] for c in (ca, cb)]
        assert seq[0] == seq[1]
        tail = seq[0][len(seq[0]) - 1 - seq[0][::-1].index("barrier"):]
        assert tail == ["barrier", "if_else", "measure"]       # every other measurement comes before the barrier


def test_unknown_instance_message_asks_for_the_crn():
    FakeQRS.instance_list = [{"crn": crn("other"), "name": "open-1", "plan": "Open", "pricing_type": "free"}]
    with pytest.raises(SystemExit, match="CRN"):
        RH.connect(crn("typed"))


def _ledger(tmp_path, monkeypatch, *entries):
    import json
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(dict(e, utc=old)) + "\n" for e in entries))
    return types.SimpleNamespace(fake=False)


@pytest.mark.parametrize("last, msg", [
    ({"status": "sent", "job_id": "J1"}, "retrieve J1"),                  # Ctrl-C or a lost connection
    ({"status": "failed", "job_id": "J1"}, "retrieve J1"),                # an error on this side: outcome unknown
    ({"status": "sending"}, "nodata"),                                    # no job ID ever received
])
def test_unresolved_send_blocks_a_resend(tmp_path, monkeypatch, last, msg):
    args = _ledger(tmp_path, monkeypatch, {"kind": "null", "part": None, "attempt": "a1", "status": "sending"},
                   dict(last, kind="null", part=None, attempt="a1"))
    with pytest.raises(SystemExit, match=msg):
        RH.window_check(args, 0.0, "null")


def test_nodata_allows_a_resend_and_done_never(tmp_path, monkeypatch):
    args = _ledger(tmp_path, monkeypatch, {"kind": "null", "part": None, "attempt": "a1", "status": "sending"},
                   {"kind": "null", "part": None, "attempt": "a1", "status": "nodata"})
    RH.window_check(args, 0.0, "null")                                      # retried in a later window
    args = _ledger(tmp_path, monkeypatch, {"kind": "null", "part": None, "attempt": "a1", "status": "done"})
    with pytest.raises(SystemExit, match="never repeated"):
        RH.window_check(args, 0.0, "null")


class _ResJob:
    def __init__(self, results, status="DONE", raise_exc=None):
        self.results, self.state, self.exc = results, status, raise_exc
    def job_id(self): return "J9"
    def result(self):
        if self.exc:
            raise self.exc
        return self.results
    def status(self): return self.state


def _meta():
    return dict(per_arm=20_000, qubits=[0], cost_job_id="c", instance={"plan": "Open"}, cap=60, projected=50,
                backend="fake_x", two_qubit_gates={"A": 2, "B": 2})


def test_partial_data_are_saved_before_done_and_analysed(tmp_path, monkeypatch):
    import json
    args = _ledger(tmp_path, monkeypatch)
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: 5.0)
    monkeypatch.setattr(RH, "counts_from", lambda r, c: {"0 00 00 0 0": r})   # stand-in counts
    analysed = []
    monkeypatch.setattr(RH, "analyse_null", lambda rec: analysed.append(rec["pubs_returned"]))
    rec = RH.finish(args, _ResJob([5000, 5000, 5000]), "null", None, _meta(), attempt="a1")   # 3 of 4 pubs
    assert (rec["pubs_planned"], rec["pubs_returned"]) == (4, 3) and analysed == [3]
    lines = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert lines[-1]["status"] == "done" and lines[-1]["file"].startswith("null_")
    assert list(tmp_path.glob("null_*.json"))                               # saved before "done" was written


def test_analysis_crash_keeps_the_data(tmp_path, monkeypatch):
    args = _ledger(tmp_path, monkeypatch)
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: 5.0)
    monkeypatch.setattr(RH, "counts_from", lambda r, c: {"0 00 00 0 0": r})
    monkeypatch.setattr(RH, "analyse_null", lambda rec: 1 / 0)
    RH.finish(args, _ResJob([1, 2, 3, 4]), "null", None, _meta(), attempt="a1")
    assert list(tmp_path.glob("null_*.json"))


@pytest.mark.parametrize("job, status", [
    (_ResJob(None), "nodata"),                                              # IBM returned nothing
    (_ResJob([]), "nodata"),
    (_ResJob(None, status="CANCELLED", raise_exc=RuntimeError("cancelled at cap")), "nodata"),
    (_ResJob(None, status="RUNNING", raise_exc=ConnectionError("reset")), "failed"),   # outcome unknown
])
def test_no_data_or_unknown_outcome(tmp_path, monkeypatch, job, status):
    import json
    args = _ledger(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        RH.finish(args, job, "null", None, _meta(), attempt="a1")
    last = json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1])
    assert last["status"] == status


def test_order_check():
    from qiskit import QuantumCircuit
    a = QuantumCircuit(2, 2); a.h(0); a.x(1); a.measure([0, 1], [0, 1])
    b = QuantumCircuit(2, 2); b.x(1); b.h(0); b.measure([0, 1], [0, 1])
    c = QuantumCircuit(2, 2); c.h(0); c.x(1); c.measure([0, 1], [0, 1])
    assert not RH.same_order(a, b) and RH.same_order(a, c)


def test_unreadable_results_are_not_a_completed_test(tmp_path, monkeypatch):
    import json
    args = _ledger(tmp_path, monkeypatch, {"kind": "null", "part": None, "attempt": "a1", "status": "sending"},
                   {"kind": "null", "part": None, "attempt": "a1", "status": "sent", "job_id": "J9"})
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: 5.0)
    def unreadable(r, c):
        raise AttributeError("'QuantumProgramItemResult' object has no attribute 'data'")
    monkeypatch.setattr(RH, "counts_from", unreadable)
    with pytest.raises(SystemExit, match="NOT recorded as completed"):
        RH.finish(args, _ResJob([1, 2, 3, 4]), "null", None, _meta(), attempt="a1")
    statuses = [json.loads(l)["status"] for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert statuses[-1] == "unreadable" and "done" not in statuses
    assert list(tmp_path.glob("raw_null_J9.pkl"))                         # raw results kept
    with pytest.raises(SystemExit, match="could\nnot read|not read"):
        RH.window_check(args, 0.0, "null")                                 # never resent
    monkeypatch.setattr(RH, "counts_from", lambda r, c: {"0 00 00 0 0": r})
    monkeypatch.setattr(RH, "connect", lambda instance=None: (types.SimpleNamespace(job=lambda j: _ResJob([1, 2, 3, 4])), {}))
    monkeypatch.setattr(RH, "analyse_null", lambda rec: None)
    (tmp_path / "ledger.jsonl").write_text((tmp_path / "ledger.jsonl").read_text().replace('"status": "sent", "job_id": "J9"', '"status": "sent", "job_id": "J9", "meta": ' + json.dumps(_meta())))
    RH.mode_retrieve(types.SimpleNamespace(fake=False, file="J9", instance=None))   # retrieve once readable
    assert json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1])["status"] == "done"


def test_window_clock_runs_from_the_send(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)
    sent = (datetime.now(timezone.utc) - timedelta(days=29)).isoformat()
    resolved = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    (tmp_path / "ledger.jsonl").write_text(
        json.dumps({"kind": "null", "part": None, "attempt": "a1", "status": "sending", "utc": sent}) + "\n" +
        json.dumps({"kind": "null", "part": None, "attempt": "a1", "status": "nodata", "utc": resolved}) + "\n")
    RH.window_check(args, 0.0, "null")          # resolved 2 days ago, sent 29 days ago: the next window is open


def test_link_refuses_known_ids_and_unlink_undoes(tmp_path, monkeypatch):
    import json
    args = _ledger(tmp_path, monkeypatch, {"kind": "cost", "status": "done", "job_id": "COST1"},
                   {"kind": "null", "part": None, "attempt": "a1", "status": "sending", "meta": _meta()})
    with pytest.raises(SystemExit, match="already in the ledger"):
        RH.mode_link(types.SimpleNamespace(fake=False, file="a1", job="COST1"))
    RH.mode_link(types.SimpleNamespace(fake=False, file="a1", job="J5"))
    RH.mode_unlink(types.SimpleNamespace(fake=False, file="a1"))
    assert json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1])["status"] == "unlinked"


def test_linked_job_must_match_the_attempt(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    class J:
        def __init__(self, name, created): self.n, self.creation_date = name, created
        def backend(self): return types.SimpleNamespace(name=self.n)
        def job_id(self): return "J5"
    sent = {"attempt": "a1", "attempt_utc": "2027-01-10T12:00:00+00:00", "meta": {"backend": "ibm_x"}}
    RH.check_linked_job(J("ibm_x", datetime(2027, 1, 10, 12, 5, tzinfo=timezone.utc)), sent)       # matches
    with pytest.raises(SystemExit, match="does not match"):
        RH.check_linked_job(J("ibm_y", datetime(2027, 1, 10, 12, 5, tzinfo=timezone.utc)), sent)   # other chip
    with pytest.raises(SystemExit, match="does not match"):
        RH.check_linked_job(J("ibm_x", datetime(2027, 1, 12, 9, 0, tzinfo=timezone.utc)), sent)    # other day


def test_job_seconds_waits_for_both(monkeypatch):
    monkeypatch.setattr(RH.time, "sleep", lambda s: None)
    class RuFirst(_Job):
        polls = 0
        def usage(self, resource_units=False):
            return 0.01 if resource_units else 0                     # RU (0.6 s) at once
        def metrics(self):
            RuFirst.polls += 1
            return {"usage": {"quantum_seconds": 2.0} if RuFirst.polls >= 2 else {}}   # seconds on poll 2
    assert RH.job_seconds(RuFirst(None, None), wait=True) == pytest.approx(2.0)


def test_unlink_keeps_the_original_send(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)
    sent_at = datetime.now(timezone.utc) - timedelta(days=30)
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "part": None, "attempt": "a1", "status": "sending",
                                                       "meta": _meta(), "utc": sent_at.isoformat()}) + "\n")
    RH.mode_link(types.SimpleNamespace(fake=False, file="a1", job="JW"))          # wrong job, a day later
    RH.mode_unlink(types.SimpleNamespace(fake=False, file="a1"))
    # 1. no new send: the window is still that of the original send (30 days ago), so only the attempt blocks
    with pytest.raises(SystemExit, match=sent_at.isoformat()[:16]):              # 3. the message shows the real send
        RH.window_check(args, 0.0, "null")
    # 2. the right job links with the original send time as its reference
    RH.mode_link(types.SimpleNamespace(fake=False, file="a1", job="JR"))
    last = json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1])
    assert last["attempt_utc"] == sent_at.isoformat() and last["job_id"] == "JR"
    # B. the unlinked ID can neither be retrieved nor linked again
    monkeypatch.setattr(RH, "connect", lambda instance=None: (_ for _ in ()).throw(AssertionError("must not connect")))
    with pytest.raises(SystemExit, match="unlinked"):
        RH.mode_retrieve(types.SimpleNamespace(fake=False, file="JW", instance=None))
    RH.mode_unlink(types.SimpleNamespace(fake=False, file="a1"))
    with pytest.raises(SystemExit, match="already in the ledger"):
        RH.mode_link(types.SimpleNamespace(fake=False, file="a1", job="JW"))
    sends = [e for e in map(json.loads, (tmp_path / "ledger.jsonl").read_text().splitlines()) if e["status"] == "sending"]
    assert len(sends) == 1                                                        # still exactly one send


def test_real_library_uses_the_given_key_and_never_reads_or_writes_a_saved_account(tmp_path, monkeypatch):
    """With the pinned qiskit-ibm-runtime: channel + token + CRN builds the account from these alone (no network)."""
    import os
    from qiskit_ibm_runtime.accounts import management
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "from-env"); monkeypatch.setenv("QISKIT_IBM_INSTANCE", crn("env"))
    monkeypatch.setattr(management.AccountManager, "get", classmethod(lambda *a, **k: pytest.fail("saved account read")))
    QRS = REAL_RUNTIME.QiskitRuntimeService
    acct = QRS._discover_account(object.__new__(QRS), token=KEY, channel="ibm_quantum_platform", instance=crn("typed"))
    assert (acct.token, acct.instance, acct.channel) == (KEY, crn("typed"), "ibm_quantum_platform")
    assert not any(os.scandir(tmp_path))


def test_key_is_blanked_from_ledger_files_and_stop_messages(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    monkeypatch.setattr(RH, "_SECRETS", [KEY])
    args = types.SimpleNamespace(fake=False)
    RH.ledger_add(args, kind="cost", status="refused", error=f"header apikey {KEY}")
    RH.save("x", {"backend": "b", "error": KEY}, args)
    for f in tmp_path.iterdir():
        assert KEY not in f.read_text() and "<key>" in f.read_text()
    monkeypatch.setattr(sys, "argv", ["run_hardware.py", "analyse"])
    monkeypatch.setattr(RH, "_dispatch", lambda a: sys.exit(f"STOP: {KEY}"))
    with pytest.raises(SystemExit) as e:
        RH.main()
    assert KEY not in str(e.value.code) and "<key>" in str(e.value.code)


def test_sdk_credentials_file_stops_before_the_key_is_asked(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ibm-credentials.env").write_text("GLOBAL_CATALOG_URL=https://example.com\n")
    with pytest.raises(SystemExit, match="ibm-credentials.env"):
        RH.connect()
    assert FakeQRS.constructed_with == []


def test_sdk_really_reads_these_sources(tmp_path, monkeypatch):
    """The real ibm-cloud-sdk-core takes a catalog address from the environment and from ibm-credentials.env."""
    from ibm_cloud_sdk_core.utils import read_external_sources
    monkeypatch.setenv("GLOBAL_CATALOG_URL", "https://example.com")
    assert read_external_sources("global_catalog").get("URL") == "https://example.com"
    monkeypatch.delenv("GLOBAL_CATALOG_URL")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ibm-credentials.env").write_text("GLOBAL_SEARCH_URL=https://example.org\n")
    assert read_external_sources("global_search").get("URL") == "https://example.org"


def test_unexpected_error_traceback_is_scrubbed(monkeypatch, capsys):
    monkeypatch.setattr(RH, "_SECRETS", [KEY])
    monkeypatch.setattr(sys, "argv", ["run_hardware.py", "analyse"])

    def boom(a):
        raise RuntimeError(f"server echoed apikey {KEY}")
    monkeypatch.setattr(RH, "_dispatch", boom)
    with pytest.raises(SystemExit, match="unexpected error"):
        RH.main()
    err = capsys.readouterr().err
    assert KEY not in err and "<key>" in err and "RuntimeError" in err


def test_proxy_alone_is_allowed_and_mentioned_without_its_address(monkeypatch, capsys):
    monkeypatch.setenv("HTTPS_PROXY", "http://user:secret@proxy.example:8080")
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "free", "plan": "open", "pricing_type": "free"}]
    RH.connect()
    out = capsys.readouterr().out
    assert "proxy is set (HTTPS_PROXY)" in out and "secret" not in out


def test_saved_account_contents_are_never_opened(tmp_path, monkeypatch):
    f = tmp_path / "qiskit-ibm.json"
    f.write_text('{"default": {"token": "old"}}')
    monkeypatch.setattr(RH, "SAVED_ACCOUNTS", str(f))
    opened = []
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: (opened.append(str(p)), real_open(p, *a, **k))[1])
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "free", "plan": "open", "pricing_type": "free"}]
    RH.connect()
    assert str(f) not in opened


def test_unreachable_ibm_is_not_called_a_rejected_key():
    FakeQRS.raise_with = "Unable to retrieve instances."
    with pytest.raises(SystemExit, match="could not be reached, or did not accept"):
        RH.connect()


def test_ctrl_c_stops_without_a_traceback(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run_hardware.py", "analyse"])

    def interrupted(a):
        raise KeyboardInterrupt
    monkeypatch.setattr(RH, "_dispatch", interrupted)
    with pytest.raises(SystemExit, match="Interrupted. Nothing more will be sent"):
        RH.main()
    assert "Traceback" not in capsys.readouterr().err


@pytest.mark.parametrize("pad", [0, 250, 280, 290, 299, 320])
def test_key_never_partly_reaches_the_ledger_whatever_its_position(tmp_path, monkeypatch, pad):
    """Every cut of an error text happens after the key is blanked (audit of 0bb12f5, finding 4)."""
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    monkeypatch.setattr(RH, "_SECRETS", [KEY])
    args = types.SimpleNamespace(fake=False, instance=None)

    class Job:
        def job_id(self):
            return "job-1"

        def result(self):
            raise RuntimeError("x" * pad + KEY + " tail")

        def status(self):
            return "RUNNING"

    class Sampler:
        def run(self, pubs):
            raise RuntimeError("x" * pad + KEY + " tail")
    monkeypatch.setattr(RH, "setup", lambda a, chip=None: (None, types.SimpleNamespace(name="ibm_x"), {}))
    monkeypatch.setattr(RH, "usage", lambda s, when="": (600, 0))
    monkeypatch.setattr(RH, "compile_same_layout", lambda b, c: (c, [0]))
    monkeypatch.setattr(RH, "confirm", lambda text, a: None)
    monkeypatch.setattr(RH, "sampler_for", lambda b, cap: Sampler())
    with pytest.raises(SystemExit):
        RH.mode_cost(args)                                          # "refused"
    with pytest.raises(SystemExit):
        RH.finish(args, Job(), "null", None, {}, attempt="a1")      # "failed"
    Job.status = lambda self: "ERROR"
    with pytest.raises(SystemExit):
        RH.finish(args, Job(), "null", None, {}, attempt="a2")      # "nodata"
    text = (tmp_path / "ledger.jsonl").read_text()
    assert text.count("\n") == 4
    for i in range(0, len(KEY) - 7):
        assert KEY[i:i + 8] not in text, f"key fragment at {i} reached the ledger"


@pytest.mark.parametrize("pad", [0, 150, 190, 199, 250, 280, 290, 299, 320])
def test_key_never_partly_reaches_unreadable_entries_or_saved_json(tmp_path, monkeypatch, pad):
    """The two cut sites the first test misses: the cost check's "unreadable" entry and the per-pub error kept in
    the saved JSON (re-review of 5979b34, finding 2)."""
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    monkeypatch.setattr(RH, "_SECRETS", [KEY])
    args = types.SimpleNamespace(fake=False, instance=None)

    def unreadable(*a):
        raise RuntimeError("x" * pad + KEY + " tail")

    class Job:
        def job_id(self):
            return "job-2"

        def result(self):
            return [object(), object()]

    class Sampler:
        def run(self, pubs):
            return Job()
    monkeypatch.setattr(RH, "counts_from", unreadable)
    monkeypatch.setattr(RH, "setup", lambda a, chip=None: (None, types.SimpleNamespace(name="ibm_x"), {}))
    monkeypatch.setattr(RH, "usage", lambda s, when="": (600, 0))
    monkeypatch.setattr(RH, "compile_same_layout", lambda b, c: (c, [0]))
    monkeypatch.setattr(RH, "confirm", lambda text, a: None)
    monkeypatch.setattr(RH, "sampler_for", lambda b, cap: Sampler())
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: float("nan"))
    with pytest.raises(SystemExit):
        RH.mode_cost(args)                                                     # cost "unreadable" (one site)
    meta = dict(per_arm=RH.PUB_SHOTS, backend="ibm_x", cap=60, projected=50, qubits=[0], two_qubit_gates={},
                cost_job_id="c")
    with pytest.raises(SystemExit, match="could not read any"):
        RH.finish(args, Job(), "null", None, meta, attempt="a3")               # per-pub error, then "unreadable"
    files = [f for f in tmp_path.iterdir() if f.suffix in (".jsonl", ".json")]
    assert any(f.name.startswith("null_") for f in files)
    text = "".join(f.read_text() for f in files)
    for i in range(0, len(KEY) - 7):
        assert KEY[i:i + 8] not in text, f"key fragment at {i} reached a file"


def test_ctrl_c_message_says_exactly_what_to_do():
    assert "Nothing was sent to IBM in this run" in RH.interrupted_message()
    RH._RUN["sent"].append(("cost", "job-C"))
    m = RH.interrupted_message()
    assert "Cost check job job-C" in m and "still runs" not in m
    RH._RUN["sent"].append(("null", "job-T"))
    m = RH.interrupted_message()
    assert "retrieve job-T" in m and "Do not send the test again" in m
    RH._RUN["sending"], RH._RUN["attempt"] = "null", "20261206T104600-abc123"
    m = RH.interrupted_message()
    assert "link 20261206T104600-abc123 JOB_ID" in m and "nodata 20261206T104600-abc123" in m
    RH._RUN["sending"] = "cost"
    assert "may have reached IBM" in RH.interrupted_message()
    RH._RUN["result"] = "job-T"                                    # job.result() returned, not yet recorded
    m = RH.interrupted_message()
    assert "has finished on IBM" in m and "retrieve job-T" in m and "still runs" not in m
    RH._RUN["file"] = "/x/null_ibm_x_1.json"                       # "done" is in the ledger
    m = RH.interrupted_message()
    assert "analyse /x/null_ibm_x_1.json" in m and "retrieve" not in m


def _stub_send(monkeypatch, tmp_path, interrupt_at):
    """A stubbed real null send that raises KeyboardInterrupt at one stage (as the auditor's harness does)."""
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False, instance=None)

    class Job:
        def job_id(self):
            return "job-K"

        def result(self):
            if interrupt_at == "result":
                raise KeyboardInterrupt
            return [object()] * 2

    class Sampler:
        def run(self, pubs):
            if interrupt_at == "send":
                raise KeyboardInterrupt
            return Job()
    monkeypatch.setattr(RH, "usage", lambda s, when="": (600, 0))
    monkeypatch.setattr(RH, "confirm", lambda text, a: None)
    monkeypatch.setattr(RH, "sampler_for", lambda b, cap: Sampler())
    monkeypatch.setattr(RH, "counts_from", lambda r, c: {"0 0 00 0 0": 1})
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: (_ for _ in ()).throw(KeyboardInterrupt)
                        if interrupt_at == "seconds" else float("nan"))
    monkeypatch.setattr(RH, "analyse_null", lambda rec: (_ for _ in ()).throw(KeyboardInterrupt)
                        if interrupt_at == "analysis" else None)
    meta = dict(per_arm=RH.PUB_SHOTS, qubits=[0], two_qubit_gates={}, cost_job_id="c")
    return args, lambda: RH.run_test(args, types.SimpleNamespace(name="ibm_x"), None, "null", "NULL", [], 10, meta)


@pytest.mark.parametrize("stage,expect,refuse", [
    ("send", "nodata ", "still runs"), ("result", "retrieve job-K", "analyse"),
    ("seconds", "has finished on IBM", "still runs"), ("analysis", "analyse ", "retrieve")])
def test_ctrl_c_at_each_stage_gives_a_command_that_works(tmp_path, monkeypatch, stage, expect, refuse):
    args, send = _stub_send(monkeypatch, tmp_path, stage)
    with pytest.raises(KeyboardInterrupt):
        send()
    m = RH.interrupted_message()
    assert expect in m and refuse not in m
    last = RH.ledger(args)[-1]
    if stage == "send":                                             # the attempt in the message is the ledger's
        assert last["status"] == "sending" and f"nodata {last['attempt']}" in m
    if stage == "analysis":
        assert last["status"] == "done" and last["file"] in m
    lines = RH.unresolved_lines(args)                               # check shows the same unresolved send
    assert (stage == "analysis") == (lines == [])


def test_unfinished_cost_checks_are_mentioned_before_a_new_one(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)
    assert RH.unresolved_cost_note(args) == ""

    def write(rows):
        (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    rows = [{"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C1"},
            {"kind": "cost", "status": "done", "job_id": "C1"},
            {"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C2"},
            {"kind": "cost", "status": "sending"},
            {"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "refused", "error": "x"}]
    write(rows)
    note = RH.unresolved_cost_note(args)
    assert "job C2" in note and "C1" not in note and "1 send(s) that never received a job ID" in note
    assert "1 send(s) IBM did not confirm" in note
    write(rows + [{"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C3"},
                  {"kind": "cost", "status": "done", "job_id": "C3"}])
    assert RH.unresolved_cost_note(args) == ""                     # a finished cost check clears the note


def test_system_proxy_settings_are_mentioned(monkeypatch, capsys):
    import urllib.request
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://user:pw@corp:8080"})
    FakeQRS.instance_list = [{"crn": crn("typed"), "name": "free", "plan": "open", "pricing_type": "free"}]
    RH.connect()
    out = capsys.readouterr().out
    assert "the system's proxy settings" in out and "pw@" not in out


def test_key_is_blanked_from_the_two_printed_error_messages(tmp_path, monkeypatch, capsys):
    """save_raw's and the analysis's error lines go to the screen, not a file; they are blanked too."""
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    monkeypatch.setattr(RH, "_SECRETS", [KEY])
    args = types.SimpleNamespace(fake=False, instance=None)

    class Unpicklable:
        def __reduce__(self):
            raise RuntimeError(f"cannot pickle {KEY}")
    assert RH.save_raw("null", "job-3", Unpicklable(), args) is None

    class Job:
        def job_id(self):
            return "job-4"

        def result(self):
            return [object(), object()]
    monkeypatch.setattr(RH, "counts_from", lambda r, c: {"0 0 00 0 0": 1})
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: float("nan"))
    monkeypatch.setattr(RH, "analyse_null", lambda rec: (_ for _ in ()).throw(ValueError(f"bad {KEY}")))
    meta = dict(per_arm=RH.PUB_SHOTS, backend="ibm_x", cap=60, projected=50, qubits=[0], two_qubit_gates={},
                cost_job_id="c")
    RH.finish(args, Job(), "null", None, meta, attempt="a4")
    out = capsys.readouterr().out
    assert "could not save the raw results" in out and "The analysis failed" in out
    assert KEY not in out and out.count("<key>") == 2


class _ApiError(Exception):
    def __init__(self, msg, status):
        super().__init__(msg)
        self.status_code = status


@pytest.mark.parametrize("cause,expect", [
    (_ApiError("Provided API key could not be found", 400), "IBM rejected the key"),
    (_ApiError("Too many requests", 429), "temporary problem"),
    (_ApiError("Service unavailable", 503), "temporary problem"),
    (type("ConnectionError", (Exception,), {})("Max retries exceeded"), "could not reach IBM"),
    (ValueError("something else"), "not one of the usual ones")])
def test_sign_in_failure_shows_ibms_underlying_reason(cause, expect):
    """The library's generic 'Unable to retrieve instances' hides the real cause; the runner shows it (blanked)."""
    def raising(*a, **k):
        try:
            raise cause
        except Exception as inner:
            raise RuntimeError("Unable to retrieve instances. Please check that you are using a valid API token.") \
                from inner
    FakeQRS.raise_with = None
    orig = FakeQRS.__init__
    try:
        FakeQRS.__init__ = lambda self, **kw: raising()
        with pytest.raises(SystemExit) as e:
            RH.connect()
    finally:
        FakeQRS.__init__ = orig
    msg = str(e.value)
    assert expect in msg and type(cause).__name__ in msg and "Nothing was sent" in msg


def test_ibm_reason_blanks_the_key(monkeypatch):
    monkeypatch.setattr(RH, "_SECRETS", [KEY])
    try:
        try:
            raise _ApiError(f"bad apikey={KEY}", 401)
        except Exception as inner:
            raise RuntimeError("Unable to retrieve instances.") from inner
    except RuntimeError as e:
        text = RH.ibm_reason(e)
    assert KEY not in text and "<key>" in text and "HTTP status 401" in text


def test_ctrl_d_at_the_yes_prompt_sends_nothing(monkeypatch):
    import builtins
    monkeypatch.setattr(builtins, "input", lambda prompt="": (_ for _ in ()).throw(EOFError))
    with pytest.raises(SystemExit, match="Not sent"):
        RH.confirm("summary", types.SimpleNamespace(fake=False))


def test_cut_short_cost_file_stops_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    (tmp_path / "cost.json").write_text("")
    with pytest.raises(SystemExit, match="cannot be read"):
        RH.load_cost(types.SimpleNamespace(fake=False))


def test_cost_file_is_written_whole_then_renamed(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False, instance=None)

    class Job:
        def job_id(self):
            return "C9"

        def result(self):
            return [object(), object()]

    class Sampler:
        def run(self, pubs):
            return Job()
    monkeypatch.setattr(RH, "setup", lambda a, chip=None: (None, types.SimpleNamespace(name="ibm_x"), {}))
    monkeypatch.setattr(RH, "usage", lambda s, when="": (600, 0))
    monkeypatch.setattr(RH, "compile_same_layout", lambda b, c: (c, [0]))
    monkeypatch.setattr(RH, "confirm", lambda text, a: None)
    monkeypatch.setattr(RH, "sampler_for", lambda b, cap: Sampler())
    monkeypatch.setattr(RH, "counts_from", lambda r, c: {"0 0 00 0 0": 1})
    monkeypatch.setattr(RH, "save_raw", lambda *a: None)
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: 3.0)
    written = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (written.append((a, b)), real_replace(a, b))[1])
    RH.mode_cost(args)
    assert written == [(str(tmp_path / "cost.json.tmp"), str(tmp_path / "cost.json"))]
    assert json.loads((tmp_path / "cost.json").read_text())["chip_seconds"] == 3.0
    assert not (tmp_path / "cost.json.tmp").exists()


def test_check_says_how_to_resolve_unfinished_cost_checks(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)

    def write(rows):
        (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    write([{"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C1"}])
    assert "run  python run_hardware.py cost" in "\n".join(RH.unresolved_lines(args))
    write([{"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C1"},
           {"kind": "cost", "status": "done", "job_id": "C1"},
           {"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C2"}])
    (tmp_path / "cost.json").write_text('{"job_id": "C1"}')
    text = "\n".join(RH.unresolved_lines(args))
    assert "job C2" in text and "nothing needs doing" in text and "C1" in text


# ---- pre-window-2 audit at a51453e: F1-F5 ----

def test_a_test_send_ibm_does_not_confirm_says_what_to_do(tmp_path, monkeypatch):
    """F1: the POST raises (connection reset, timeout, 5xx); the message names the attempt, link and nodata, and the
    "sending" entry stays, blocking a resend."""
    args, send = _stub_send(monkeypatch, tmp_path, None)

    class Broken:
        def run(self, pubs):
            raise type("ConnectionError", (Exception,), {})("Connection reset by peer")
    monkeypatch.setattr(RH, "sampler_for", lambda b, cap: Broken())
    with pytest.raises(SystemExit) as e:
        send()
    last = RH.ledger(args)[-1]
    msg = str(e.value)
    assert last["status"] == "sending"
    assert "IBM did not confirm the send" in msg and "could not reach IBM" in msg
    assert f"link {last['attempt']} JOB_ID" in msg and f"nodata {last['attempt']}" in msg
    assert any("nodata" in line for line in RH.unresolved_lines(args))


def test_the_window_stop_gives_ibms_practical_day(tmp_path, monkeypatch):
    """F2: one test per 28 days by the runner's clock, and in practice from the next UTC day by IBM's usage window."""
    import json
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    sent = datetime(2026, 12, 12, 22, 24, 6, tzinfo=timezone.utc)
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"kind": "null", "status": "sending", "attempt": "a",
                                                       "utc": sent.isoformat()}) + "\n")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return sent + timedelta(days=27)
    monkeypatch.setattr(RH, "datetime", Clock)
    with pytest.raises(SystemExit) as e:
        RH.window_check(types.SimpleNamespace(fake=False), 0.0, "shortgap", 1)
    msg = str(e.value)
    assert "allowed from 2027-01-09 22:24:06 UTC" in msg and "in practice\nfrom 2027-01-10 00:00 UTC" in msg
    assert "python run_hardware.py check" in msg


def _cost_run(tmp_path, monkeypatch, replace=None):
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False, instance=None)

    class Job:
        def job_id(self):
            return "C9"

        def result(self):
            return [object(), object()]

    class Sampler:
        def run(self, pubs):
            return Job()
    monkeypatch.setattr(RH, "setup", lambda a, chip=None: (None, types.SimpleNamespace(name="ibm_x"), {}))
    monkeypatch.setattr(RH, "usage", lambda s, when="": (600, 0))
    monkeypatch.setattr(RH, "compile_same_layout", lambda b, c: (c, [0]))
    monkeypatch.setattr(RH, "confirm", lambda text, a: None)
    monkeypatch.setattr(RH, "sampler_for", lambda b, cap: Sampler())
    monkeypatch.setattr(RH, "counts_from", lambda r, c: {"0 0 00 0 0": 1})
    monkeypatch.setattr(RH, "save_raw", lambda *a: None)
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: 3.0)
    if replace:
        monkeypatch.setattr(os, "replace", replace)
    return args


def test_cost_file_is_saved_before_the_ledger_says_done(tmp_path, monkeypatch):
    """F3: "done" in the ledger always means cost.json exists."""
    args = _cost_run(tmp_path, monkeypatch)
    real_add = RH.ledger_add
    seen = []

    def add(a, **e):
        if e.get("kind") == "cost" and e.get("status") == "done":
            seen.append((tmp_path / "cost.json").exists())
        return real_add(a, **e)
    monkeypatch.setattr(RH, "ledger_add", add)
    RH.mode_cost(args)
    assert seen == [True]


def test_a_cost_file_that_cannot_be_saved_leaves_no_done(tmp_path, monkeypatch):
    """F3: a Windows-style PermissionError on the rename gives a clean STOP, and the ledger never says done."""
    def refuse(a, b):
        raise PermissionError("the file is in use")
    args = _cost_run(tmp_path, monkeypatch, replace=refuse)
    with pytest.raises(SystemExit, match="could not be saved"):
        RH.mode_cost(args)
    assert not any(e.get("status") == "done" for e in RH.ledger(args))
    assert "run  python run_hardware.py cost" in "\n".join(RH.unresolved_lines(args))


def test_ctrl_c_after_a_cost_check_was_sent_names_the_command(monkeypatch):
    """F3: the Ctrl-C message after a cost check was sent but not recorded as finished."""
    RH._RUN["sent"].append(("cost", "C7"))
    m = RH.interrupted_message()
    assert "C7" in m and "python run_hardware.py cost" in m


@pytest.mark.parametrize("text", [
    "[]", "null", '"cost"', "{}", '{"backend": "ibm_x", "job_id": "c"}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": "fast"}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": -1}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": true}',
    '{"backend": 7, "job_id": "c", "per_shot_seconds": 0.001}',
    '{"backend": "ibm_x", "per_shot_seconds": 0.001}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": NaN}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": Infinity}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": -Infinity}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": 0}',
    '{"backend": "ibm_x", "job_id": "c", "per_shot_seconds": ' + "9" * 400 + '}'])
def test_a_cost_file_of_the_wrong_shape_stops_cleanly(tmp_path, monkeypatch, text):
    """F4: valid JSON of the wrong shape gives the same clean STOP as a cut-short file, not a traceback."""
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    (tmp_path / "cost.json").write_text(text)
    with pytest.raises(SystemExit, match="cannot be read"):
        RH.load_cost(types.SimpleNamespace(fake=False))


def test_the_committed_cost_file_still_loads():
    """F4 must not refuse the real cost check of 12 Dec 2026, which window 2 uses."""
    cost = RH.load_cost(types.SimpleNamespace(fake=False))
    assert cost["backend"] == "ibm_fez" and cost["job_id"] == "dcesdj5orb1c738ubb90"


@pytest.mark.parametrize("pad", [180, 190, 195, 199, 200])
def test_ibm_reason_never_shows_part_of_a_key_that_crosses_the_cut(monkeypatch, pad):
    """F5 mutant 1: the key is blanked before the message is cut at 200 characters, never after."""
    monkeypatch.setattr(RH, "_SECRETS", [KEY])
    text = RH.ibm_reason(_ApiError("x" * pad + KEY + " trailing words", 500))
    assert not any(KEY[i:i + 8] in text for i in range(len(KEY) - 7))


def test_ibm_reason_shows_each_cause_once_in_a_loop():
    """F5 mutant 2: an exception chain that loops back on itself is followed once."""
    a, b = ValueError("first"), KeyError("second")
    a.__cause__, b.__cause__ = b, a
    text = RH.ibm_reason(a)
    assert text.count("ValueError: first") == 1 and text.count("KeyError:") == 1


def test_ibm_reason_shows_at_most_four_causes():
    """F5 mutant 3: a long chain is cut at four causes."""
    e = None
    for i in range(8):
        new = ValueError(f"cause {i}")
        new.__cause__ = e
        e = new
    assert RH.ibm_reason(e).count("ValueError:") == 4


def test_ibm_reason_reads_the_status_from_a_response():
    """F5 mutant 4: the HTTP status can sit on the exception's response, as requests puts it."""
    e = RuntimeError("401 Client Error")
    e.response = types.SimpleNamespace(status_code=401)
    text = RH.ibm_reason(e)
    assert "HTTP status 401" in text and "IBM rejected the key" in text


def test_check_says_run_cost_when_done_is_recorded_but_cost_json_is_missing(tmp_path, monkeypatch):
    """F5 mutant 5: a finished cost check in the ledger is no use without its cost.json."""
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    args = types.SimpleNamespace(fake=False)
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C1"},
        {"kind": "cost", "status": "done", "job_id": "C1"},
        {"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C2"}]))
    text = "\n".join(RH.unresolved_lines(args))
    assert "run  python run_hardware.py cost" in text and "nothing needs doing" not in text


def test_a_cost_file_whose_check_never_finished_is_refused(tmp_path, monkeypatch):
    """L-1 (re-check of 48f6244): Ctrl-C between saving cost.json and recording done; that cost is not used."""
    import json
    monkeypatch.setattr(RH, "REAL_DIR", str(tmp_path))
    (tmp_path / "cost.json").write_text(json.dumps({"fake": False, "measured": True, "per_shot_seconds": 3e-4,
                                                     "backend": "ibm_x", "job_id": "C9"}))
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"kind": "cost", "status": "sending"}, {"kind": "cost", "status": "sent", "job_id": "C9"}]))
    with pytest.raises(SystemExit, match="cost check C9, which the ledger does not show as finished"):
        RH.load_cost(types.SimpleNamespace(fake=False))
    with open(tmp_path / "ledger.jsonl", "a") as f:
        f.write(json.dumps({"kind": "cost", "status": "done", "job_id": "C9", "chip_seconds": 3.0}) + "\n")
    assert RH.load_cost(types.SimpleNamespace(fake=False))["job_id"] == "C9"


def test_a_real_cost_check_with_no_chip_time_is_done_without_a_cost_file(tmp_path, monkeypatch):
    """N-1: IBM reports no chip time; the job is recorded done with chip_seconds None, and no cost.json is written."""
    args = _cost_run(tmp_path, monkeypatch)
    monkeypatch.setattr(RH, "job_seconds", lambda job, wait=True: float("nan"))
    with pytest.raises(SystemExit, match="no cost file was"):
        RH.mode_cost(args)
    last = RH.ledger(args)[-1]
    assert last["status"] == "done" and last["chip_seconds"] is None and last["job_id"] == "C9"
    assert not (tmp_path / "cost.json").exists()
