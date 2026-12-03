"""Checks that run_hardware.py's money safeguards stop before anything is sent.  python -m pytest test_run_hardware.py"""
import sys, types
import pytest
pytest.importorskip("qiskit")            # the capsule experiments need qiskit; chronopost does not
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
    with pytest.raises(SystemExit, match="not on the free Open Plan"):
        RH.connect()


def test_open_named_but_paid_pricing_is_refused():
    FakeQRS.account_instance = "crn:x"
    FakeQRS.instance_list = [{"crn": "crn:x", "name": "x", "plan": "Open", "pricing_type": "paid"}]
    with pytest.raises(SystemExit, match="not on the free Open Plan"):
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
