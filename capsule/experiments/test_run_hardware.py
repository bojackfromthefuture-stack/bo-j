"""Checks that run_hardware.py's money safeguards stop before anything is sent.  python -m pytest test_run_hardware.py"""
import sys, types
import pytest
for _m in ("qiskit", "qiskit_aer", "qiskit_ibm_runtime"):   # the capsule experiments need these; chronopost does not
    pytest.importorskip(_m)
import run_hardware as RH  # noqa: E402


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


def test_budget_refusals():
    per_shot = 4e-4                                     # 0.4 ms per shot
    assert RH.fit_null(1000, per_shot) == RH.NULL_SHOTS
    small = RH.fit_null(60, per_shot)                   # 60 s fits fewer shots, not below the minimum
    assert small is not None and RH.MIN_SHOTS <= small < RH.NULL_SHOTS
    assert RH.fit_null(10, per_shot) is None            # below the minimum: wait, don't run
    gaps, per_arm = RH.fit_gap(10, per_shot)
    assert gaps is None
    gaps, per_arm = RH.fit_gap(1000, per_shot)
    assert gaps == RH.GAPS_US and per_arm == RH.GAP_SHOTS


def test_job_refused_when_projection_exceeds_remaining(monkeypatch):
    class S:
        def usage(self): return {"usage_remaining_seconds": 100}
    args = types.SimpleNamespace(fake=True)
    with pytest.raises(SystemExit, match="exceeds the free time left"):
        RH.run_job(args, None, S(), "X", [], est=50)    # 50 > 100 - 60 margin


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
