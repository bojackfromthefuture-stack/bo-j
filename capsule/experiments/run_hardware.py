"""
Run the two small capsule experiments on a real IBM quantum chip, under HARDWARE_PLAN_v3.txt,
spread over several 28-day windows and without ever spending money.

  python run_hardware.py check                     # free: account, plan, free time, chip, ledger. No jobs.
  python run_hardware.py cost                      # ~4,000 shots (a few seconds): chip time per shot
  python run_hardware.py null                      # window 1: the A/B null test
  python run_hardware.py shortgap --part 1         # window 2: short-gap test, gaps 0 and 300 us
  python run_hardware.py shortgap --part 2         # window 3: short-gap test, gaps 20 and 100 us
  python run_hardware.py retrieve JOB_ID           # fetch a test job's result after an interruption (free)
  python run_hardware.py analyse FILE.json         # re-analyse saved raw data, offline

Safeguards (each one stops the script before anything is sent):
  1. Open Plan only. The account must name one instance explicitly; its plan name must contain "Open" and
     IBM must report its pricing type as "free". Anything else (paygo, paid, trial, subscription, unknown)
     is refused.
  2. One test per 28-day window. Before a test is sent, the ledger of this project's real jobs
     (logs/hardware/ledger.jsonl) must show no test in the last 28 days, and IBM must report that no more
     than a cost check's worth of time (30 s) has been used in the current window.
  3. A hard ceiling of 300 s of chip time per test job, half of the free 10 minutes, whatever IBM reports
     as left. Projections use a cost measured on the same real chip, multiplied by 1.5; the job is sent
     only if the projection fits under the ceiling and inside the free time left minus a 60 s margin.
  4. Every job carries max_execution_time (IBM stops it at the cap). A cost check is capped at 15 s.
  5. Every circuit of a test job runs on the same physical qubits, and arms A and B must compile to the
     same gate counts, or nothing is sent. (Each job is placed against that day's calibration, so the two
     short-gap parts, weeks apart, will usually use different qubits.)
  6. Nothing is sent until you type YES after seeing the chip, the shots and the projected time.

Add --fake to rehearse any mode locally on IBM's simulated Heron chip (no account, no cost). Rehearsal
files go to logs/hardware/rehearsal/, which git ignores; a real run never reads them.
"""
import argparse, hashlib, json, os, sys, time
from datetime import datetime, timedelta, timezone
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lab_null_test as NULL                      # noqa: E402
import short_gap_capsule as GAP                   # noqa: E402

PLAN_NAME = "HARDWARE_PLAN_v3.txt"
PLAN_FILE = os.path.join(HERE, "..", PLAN_NAME)
REAL_DIR = os.path.join(HERE, "..", "logs", "hardware")
FAKE_DIR = os.path.join(REAL_DIR, "rehearsal")
FREE_SECONDS = 600            # Open Plan: 10 minutes per 28-day rolling window
WINDOW = timedelta(days=28)
MARGIN = 60                   # never plan to use the last minute
TEST_CEILING = 300            # hard cap on any test job, seconds of chip time (plan section 1)
COST_CAP = 15                 # cap on the cost-check job
COST_ALLOWANCE = 30           # IBM-reported use in the window that still counts as "only a cost check"
PUB_SHOTS = 10_000            # shots per pub; arms alternate pub by pub
NULL_SHOTS = 200_000          # per arm (plan section 4)
GAP_SHOTS = 100_000           # per arm per gap (plan section 5)
GAP_PARTS = {1: [0, 300], 2: [20, 100]}
MIN_SHOTS = 50_000            # smallest reduced run the plan allows, per arm (per gap)
COST_SHOTS = 2_000            # per arm in the cost check
SAFETY = 1.5                  # projections are multiplied by this
# The exact library versions this script was checked against (requirements-ibm.txt). A real run refuses any
# other version: IBM's API changes between releases, and an unchecked change could break a safeguard.
PINNED = {"qiskit-ibm-runtime": "0.52.1", "qiskit": "2.6.2", "qiskit-aer": "0.18.4",
          "qiskit-mitigation": "0.1.1", "samplomatic": "0.21.0", "ibm-quantum-schemas": "0.13.20261016"}
SEED = 7


# ----------------------------------------------------------------------------------------- account ---
def plan_hash():
    with open(PLAN_FILE, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def check_versions():
    """Refuse a real run unless the installed Qiskit packages are exactly the pinned ones."""
    from importlib import metadata
    wrong = []
    for pkg, want in PINNED.items():
        try:
            have = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            have = "not installed"
        if have != want:
            wrong.append(f"{pkg} {have} (needs {want})")
    if wrong:
        sys.exit("STOP: these packages are not the versions this script was checked against:\n  " + "\n  ".join(wrong) +
                 "\nInstall them with:  pip install -r requirements-ibm.txt\nNothing was sent.")


def connect(instance=None):
    """Return (service, info). Refuse anything that is not an explicit Open Plan instance."""
    check_versions()
    from qiskit_ibm_runtime import QiskitRuntimeService
    if not QiskitRuntimeService.saved_accounts():
        sys.exit("No saved IBM account. Run once in Python:\n  from qiskit_ibm_runtime import QiskitRuntimeService\n"
                 "  QiskitRuntimeService.save_account(channel='ibm_quantum_platform', token='<API key>',\n"
                 "                                    instance='<Open Plan instance CRN>', set_as_default=True)")
    probe = QiskitRuntimeService(instance=instance) if instance else QiskitRuntimeService()
    crn = instance or probe.active_account().get("instance")
    if not crn:
        sys.exit("STOP: the saved account names no instance. Without one, IBM may pick any instance on your\n"
                 "account, including a paid one. Save the account again with instance='<Open Plan CRN>'.")
    entry = next((i for i in probe.instances() if i.get("crn") == crn), None)
    if entry is None:
        sys.exit("STOP: the account's instance was not found among this account's instances. The account must be\n"
                 "saved with the instance's CRN (the long 'crn:v1:...' string on IBM's Instances page), not its name.\n"
                 "Nothing was sent.")
    plan, pricing = str(entry.get("plan", "")), str(entry.get("pricing_type", ""))
    print(f"instance: {entry.get('name')}  plan: {plan!r}  pricing: {pricing!r}")
    if "open" not in plan.lower() or pricing.strip().lower() != "free":
        sys.exit("STOP: this instance is not confirmed as the free Open Plan (plan name must contain 'Open' and\n"
                 "pricing must be 'free'). Nothing was sent. Do not work around this check.")
    return QiskitRuntimeService(instance=crn), {"instance_name": entry.get("name"), "plan": plan, "pricing_type": pricing}


def usage(service, when=""):
    """(remaining, consumed) seconds in the current 28-day window, as IBM reports them.

    IBM now counts usage in resource units (1 RU = 1 minute of QPU time for standard workloads) and says
    the older seconds fields may go stale or disappear. Both are read; where both are present, the more
    cautious value is used (the larger consumption, the smaller remainder). With neither, 0 s are left."""
    u = service.usage()

    def num(key, scale=1.0):
        v = u.get(key)
        return None if v is None else float(v) * scale

    used = [x for x in (num("usage_consumed_ru", 60), num("usage_consumed_seconds")) if x is not None]
    left = [x for x in (num("usage_remaining_ru", 60), num("usage_remaining_seconds")) if x is not None]
    consumed = max(used) if used else float("nan")
    if left:
        rem = min(left)
    elif used:
        rem = FREE_SECONDS - consumed
    else:
        rem = 0.0
    print(f"IBM reports{when}: {consumed:.0f} s used in this 28-day window, {rem:.0f} s of free chip time left")
    return rem, consumed


def pick_backend(service, name=None):
    cands = list(service.backends(min_num_qubits=7, dynamic_circuits=True, operational=True, simulator=False))
    if name is not None:
        cands = [b for b in cands if b.name == name]
        if not cands:
            sys.exit(f"STOP: {name}, the chip the cost check measured, is not available now. Run the cost check\n"
                     f"again (plan section 3) so the cost is measured on the chip the test will use.")
    if not cands:
        sys.exit("STOP: no operational chip with dynamic circuits is available to this instance.")
    best = min(cands, key=lambda b: b.status().pending_jobs)
    print(f"chip: {best.name}  ({best.num_qubits} qubits, {best.status().pending_jobs} jobs queued)")
    return best


class FakeService:
    """--fake: a pretend Open Plan instance with the given free time, for rehearsals."""
    def __init__(self, remaining=FREE_SECONDS, consumed=0.0):
        self.remaining, self.consumed = remaining, consumed

    def usage(self):
        return {"usage_remaining_seconds": self.remaining, "usage_consumed_seconds": self.consumed}


def out_dir(args):
    return FAKE_DIR if args.fake else REAL_DIR


def setup(args, chip=None):
    if args.fake:
        from qiskit_ibm_runtime.fake_provider import FakeTorino
        print("REHEARSAL on IBM's simulated chip (FakeTorino): nothing is sent to IBM, nothing is used.")
        return FakeService(args.fake_remaining, args.fake_consumed), FakeTorino(), {"plan": "fake", "pricing_type": "fake"}
    service, info = connect(args.instance)
    return service, pick_backend(service, chip), info


# ------------------------------------------------------------------------------------------ ledger ---
def ledger_path(args):
    return os.path.join(out_dir(args), "ledger.jsonl")


def ledger(args):
    p = ledger_path(args)
    if not os.path.exists(p):
        return []
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def ledger_add(args, **entry):
    os.makedirs(out_dir(args), exist_ok=True)
    entry["utc"] = datetime.now(timezone.utc).isoformat()
    with open(ledger_path(args), "a") as f:
        f.write(json.dumps(entry) + "\n")


def stop(args, msg):
    """Stop a real run; in a rehearsal, say where a real run would stop and carry on."""
    if args.fake:
        print("(rehearsal) a real run would stop here: " + msg.replace("\n", " "))
    else:
        sys.exit(msg)


def window_check(args, consumed, kind, part=None):
    """Plan section 2: at most one test per 28-day window, in the order null, short-gap 1, short-gap 2."""
    now = datetime.now(timezone.utc)
    recent = [e for e in ledger(args) if e.get("kind") in ("null", "shortgap")
              and now - datetime.fromisoformat(e["utc"]) < WINDOW]
    if recent:
        last = max(datetime.fromisoformat(e["utc"]) for e in recent)
        stop(args, f"STOP: a test was already sent on {last:%Y-%m-%d %H:%M} UTC. Plan section 2 allows one test per\n"
                   f"28-day window; the next is allowed from {last + WINDOW:%Y-%m-%d %H:%M} UTC.")
    if not np.isfinite(consumed) or consumed > COST_ALLOWANCE:
        stop(args, f"STOP: IBM reports {consumed:.0f} s already used in this window, more than a cost check (or no\n"
                   f"figure at all). Plan section 2 runs a test only in a window with no other use.")
    done = [e for e in ledger(args) if e.get("status") == "done"]
    if kind == "null" and any(e.get("kind") == "null" for e in done):
        stop(args, "STOP: the null test has already been completed; it is never repeated (addendum B).")
    if kind == "shortgap" and any(e.get("kind") == "shortgap" and e.get("part") == part for e in done):
        stop(args, f"STOP: short-gap part {part} has already been completed; it is never repeated (addendum B).")
    if kind == "shortgap" and not any(e.get("kind") == "null" for e in done):
        stop(args, "STOP: the null test runs first (plan section 2).")
    if kind == "shortgap" and part == 2 and not any(e.get("kind") == "shortgap" and e.get("part") == 1 for e in done):
        stop(args, "STOP: short-gap part 1 runs before part 2 (plan section 2).")


# ---------------------------------------------------------------------------------------- circuits ---
def compile_same_layout(backend, circuits):
    """Transpile every circuit onto the same physical qubits; stop if that fails, or if an (A, B) pair has
    different gate counts (plan section 2). The counts are per gate type, outside conditional blocks: the arms
    are meant to differ only in which register sets the flag."""
    from qiskit import transpile
    first = transpile(circuits[0], backend, optimization_level=1, seed_transpiler=SEED)
    layout = first.layout.initial_index_layout(filter_ancillas=True)
    out = [first] + [transpile(c, backend, optimization_level=1, seed_transpiler=SEED, initial_layout=layout)
                     for c in circuits[1:]]
    finals = {tuple(c.layout.final_index_layout()) for c in out}
    if len(finals) != 1:
        sys.exit(f"STOP: the circuits did not all compile onto the same qubits ({finals}). Nothing was sent.")
    for a, b in zip(out[0::2], out[1::2]):                 # circuits come in (arm A, arm B) pairs
        if a.count_ops() != b.count_ops():
            sys.exit(f"STOP: arms A and B compiled to different gate counts ({dict(a.count_ops())} vs "
                     f"{dict(b.count_ops())}). Nothing was sent.")
    return out, list(finals.pop())


def two_qubit_count(qc):
    return sum(v for k, v in qc.count_ops().items() if k in ("cz", "ecr", "cx", "rzz"))


def sampler_for(backend, cap_seconds):
    from qiskit_ibm_runtime import SamplerV2
    s = SamplerV2(mode=backend)
    s.options.max_execution_time = max(1, int(np.floor(cap_seconds)))
    s.options.dynamical_decoupling.enable = False          # identical, plain timing in both arms
    s.options.twirling.enable_gates = False
    s.options.twirling.enable_measure = False
    return s


def counts_from(pub_result, circuit):
    """Aer-style counts ('reg_n ... reg_1' keys) from a SamplerV2 result, so the analysis code is unchanged."""
    regs = [c.name for c in circuit.cregs][::-1]
    cols = [pub_result.data[r].get_bitstrings() for r in regs]
    out = {}
    for key in map(" ".join, zip(*cols)):
        out[key] = out.get(key, 0) + 1
    return out


def job_seconds(job, wait=True):
    """Chip time IBM reports for a finished job, in seconds; polls briefly because the figure can appear late.

    IBM now reports usage in resource units (1 RU = 60 s of QPU time for standard workloads) and says the
    older seconds fields may go away. Both are read; where both are present the larger is used, because a
    larger cost per shot only ever means fewer shots. With neither, NaN: the caller then stops."""
    for _ in range(7 if wait else 1):
        found = []
        try:
            ru = job.usage(resource_units=True)          # 0 until IBM's figure is final
            if ru and float(ru) > 0:
                found.append(float(ru) * 60)
        except Exception:
            pass
        try:
            u = job.metrics().get("usage", {}) or {}
            for k in ("quantum_seconds", "qpu_charge_time_seconds", "seconds"):
                if u.get(k):
                    found.append(float(u[k]))
                    break
        except Exception:
            pass
        if found:
            return max(found)
        if wait:
            time.sleep(10)
    return float("nan")


def confirm(text, args):
    print("\n" + text)
    if args.fake:
        print("(rehearsal: no confirmation needed)")
        return
    if input("Type YES to send this job to IBM: ").strip() != "YES":
        sys.exit("Not sent.")


def save(name, record, args):
    d = out_dir(args)
    os.makedirs(d, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(d, f"{name}_{record['backend']}_{stamp}.json")
    with open(path, "w") as f:
        json.dump(record, f, indent=1)
    print(f"raw data saved: {path}")
    return path


# ----------------------------------------------------------------------------------------- budget ---
def load_cost(args):
    p = os.path.join(out_dir(args), "cost.json")
    if not os.path.exists(p):
        sys.exit("STOP: run the cost check first:  python run_hardware.py cost" + (" --fake" if args.fake else ""))
    with open(p) as f:
        cost = json.load(f)
    if not args.fake and (cost.get("fake") or not cost.get("measured")):
        sys.exit("STOP: the saved cost is not a measurement from a real chip. Run:  python run_hardware.py cost")
    return cost


def projected(shots_total, per_shot, extra_per_shot=0.0):
    return SAFETY * shots_total * (per_shot + extra_per_shot)


def budget(rem):
    return min(TEST_CEILING, rem - MARGIN)


def fit_null(limit, per_shot):
    for per_arm in range(NULL_SHOTS, MIN_SHOTS - 1, -PUB_SHOTS):
        if projected(2 * per_arm, per_shot) <= limit:
            return per_arm
    return None


def fit_gap(limit, per_shot, gaps):
    for per_arm in range(GAP_SHOTS, MIN_SHOTS - 1, -PUB_SHOTS):
        if sum(projected(2 * per_arm, per_shot, g * 1e-6) for g in gaps) <= limit:
            return per_arm
    return None


# ------------------------------------------------------------------------------------------- modes ---
def mode_check(args):
    service, backend, info = setup(args)
    rem, consumed = usage(service)
    (ca, cb), q = compile_same_layout(backend, [NULL.build("A"), NULL.build("B")])
    print(f"null test: {two_qubit_count(ca)} / {two_qubit_count(cb)} two-qubit gates (A / B), qubits {q}")
    gap_circs, q2 = compile_same_layout(backend, [GAP.build(a, g) for g in (0, 20, 100, 300) for a in "AB"])
    print(f"short-gap test: {[two_qubit_count(c) for c in gap_circs]} two-qubit gates, all on qubits {q2}")
    print("  (placements shown are for today's calibration; each real job is placed again when it is sent)")
    done = [e for e in ledger(args) if e.get("status") == "done"]
    print(f"ledger: {len(done)} finished real jobs: " + ", ".join(f"{e['kind']} {e['utc'][:10]}" for e in done))
    print(f"plan: {PLAN_NAME} sha256 {plan_hash()[:16]}...  Nothing was sent.")


def mode_cost(args):
    service, backend, info = setup(args)
    rem, _ = usage(service)
    if rem - MARGIN < COST_CAP:
        sys.exit("STOP: too little free time left for even a cost check; wait for the window to roll on.")
    circs, qubits = compile_same_layout(backend, [NULL.build("A"), NULL.build("B")])
    confirm(f"COST CHECK on {getattr(backend, 'name', backend)}: {2 * COST_SHOTS:,} shots of the null-test circuits.\n"
            f"Expected 1-3 s of chip time; IBM stops it at {COST_CAP} s. Free time left: {rem:.0f} s.\n"
            f"These shots only measure cost; they are not part of any result (plan section 3).", args)
    s = sampler_for(backend, COST_CAP)
    ledger_add(args, kind="cost", status="sending", backend=getattr(backend, "name", "fake"), cap=COST_CAP)
    try:
        job = s.run([(c, None, COST_SHOTS) for c in circs])
    except Exception as e:
        ledger_add(args, kind="cost", status="refused", error=str(e)[:300])
        sys.exit(f"IBM did not accept the cost check ({e}). Nothing ran. Report this before changing any setting.")
    ledger_add(args, kind="cost", status="sent", job_id=job.job_id())
    print(f"job {job.job_id()} sent; waiting...")
    job.result()
    used = job_seconds(job, wait=not args.fake)
    measured = bool(np.isfinite(used) and used > 0)
    ledger_add(args, kind="cost", status="done", job_id=job.job_id(), chip_seconds=used if measured else None)
    if not measured:
        if not args.fake:
            sys.exit(f"STOP: IBM reported no chip time for job {job.job_id()}, so the cost is unknown. Nothing more\n"
                     "will be sent. Check the job's usage on IBM Quantum Platform before trying again.")
        used = 2 * COST_SHOTS * 4e-4                   # rehearsal only: an ASSUMED 0.4 ms per shot
    per_shot = used / (2 * COST_SHOTS)                 # includes fixed job overhead: errs on the high side
    rec = dict(backend=getattr(backend, "name", "fake"), job_id=job.job_id(), shots=2 * COST_SHOTS, qubits=qubits,
               chip_seconds=used, per_shot_seconds=per_shot, measured=measured,
               measured_utc=datetime.now(timezone.utc).isoformat(), fake=bool(args.fake))
    os.makedirs(out_dir(args), exist_ok=True)
    with open(os.path.join(out_dir(args), "cost.json"), "w") as f:
        json.dump(rec, f, indent=1)
    label = "measured" if measured else "ASSUMED for the rehearsal, not measured"
    print(f"\ncost check: {used:.1f} s of chip time ({label}) -> {per_shot * 1e3:.3f} ms per shot (upper estimate)")
    print(f"projected with x{SAFETY} safety, against the {TEST_CEILING} s ceiling per test:")
    n = fit_null(TEST_CEILING, per_shot)
    print(f"  window 1, null test: " + (f"{n:,} shots per arm, {projected(2 * n, per_shot):.0f} s" if n else "does not fit"))
    for part, gaps in GAP_PARTS.items():
        m = fit_gap(TEST_CEILING, per_shot, gaps)
        print(f"  window {part + 1}, short-gap part {part} (gaps {gaps} us): " +
              (f"{m:,} shots per arm per gap, {sum(projected(2 * m, per_shot, g * 1e-6) for g in gaps):.0f} s"
               if m else "does not fit"))


def interleaved_pubs(circ_a, circ_b, per_arm):
    pubs, arms = [], []
    for _ in range(per_arm // PUB_SHOTS):
        pubs += [(circ_a, None, PUB_SHOTS), (circ_b, None, PUB_SHOTS)]
        arms += ["A", "B"]
    return pubs, arms


def run_test(args, backend, service, kind, label, pubs, est, meta, part=None):
    rem, consumed = usage(service, " (re-checked just before sending)")
    window_check(args, consumed, kind, part)
    if est > budget(rem):
        sys.exit(f"STOP: projected {est:.0f} s is above the limit of {budget(rem):.0f} s (the {TEST_CEILING} s ceiling,\n"
                 f"or the free time left minus {MARGIN} s). Nothing was sent.")
    cap = min(budget(rem), est)
    shots = sum(p[2] for p in pubs)
    confirm(f"{label} on {getattr(backend, 'name', backend)}: {shots:,} shots in {len(pubs)} alternating pubs.\n"
            f"Projected chip time (with x{SAFETY} safety): {est:.0f} s. IBM stops it at {cap:.0f} s.\n"
            f"Free time left: {rem:.0f} s of the free Open Plan allowance; this cannot be charged.", args)
    s = sampler_for(backend, cap)
    meta = dict(meta, cap=cap, projected=est, backend=getattr(backend, "name", "fake"))
    ledger_add(args, kind=kind, part=part, status="sending", meta=meta)
    job = s.run(pubs)                     # if this raises, the "sending" entry still blocks the window (fail-safe)
    ledger_add(args, kind=kind, part=part, status="sent", job_id=job.job_id(), meta=meta)
    print(f"job {job.job_id()} sent; waiting (queue times vary). If this is interrupted, the job still runs on IBM;\n"
          f"fetch its result later with:  python run_hardware.py retrieve {job.job_id()}")
    return finish(args, job, kind, part, meta)


def finish(args, job, kind, part, meta, info=None):
    """Wait for a sent test job, record it in the ledger, then build, analyse and save its record."""
    try:
        res = job.result()
    except Exception as e:
        ledger_add(args, kind=kind, part=part, status="failed", job_id=job.job_id(), error=str(e)[:300])
        sys.exit(f"The job did not complete ({e}). It counts as this window's test; nothing more will be sent.")
    used = job_seconds(job, wait=not args.fake)
    ledger_add(args, kind=kind, part=part, status="done", job_id=job.job_id(),
               chip_seconds=used if np.isfinite(used) else None)
    circuits = test_circuits(kind, part)
    order = pub_order(kind, part, meta["per_arm"])
    rec = dict(test=kind, part=part, plan=PLAN_NAME, plan_sha256=plan_hash(), backend=meta["backend"],
               job_id=job.job_id(), fake=bool(args.fake), chip_seconds=used if np.isfinite(used) else None,
               max_execution_time=meta["cap"], projected_seconds=meta["projected"], shots_per_arm=meta["per_arm"],
               pub_shots=PUB_SHOTS, transpile_seed=SEED, qubits=meta["qubits"],
               two_qubit_gates=meta["two_qubit_gates"], cost_job_id=meta["cost_job_id"],
               finished_utc=datetime.now(timezone.utc).isoformat(), instance=info or meta.get("instance"),
               pubs=[])
    if kind == "shortgap":
        rec["gaps_us"] = GAP_PARTS[part]
    for i, (g, a) in enumerate(order):
        entry = {"arm": a, "counts": counts_from(res[i], circuits[(g, a)])}
        if g is not None:
            entry["gap_us"] = g
        rec["pubs"].append(entry)
    (analyse_null if kind == "null" else analyse_gap)(rec)
    save("null" if kind == "null" else f"shortgap_part{part}", rec, args)
    return rec


def test_circuits(kind, part):
    """Untranspiled circuits keyed by (gap, arm): only their classical registers are used, to read results."""
    if kind == "null":
        return {(None, a): NULL.build(a) for a in "AB"}
    return {(g, a): GAP.build(a, g) for g in GAP_PARTS[part] for a in "AB"}


def pub_order(kind, part, per_arm):
    """(gap, arm) of every pub, in the order they were sent."""
    blocks = per_arm // PUB_SHOTS
    if kind == "null":
        return [(None, a) for _ in range(blocks) for a in "AB"]
    return [(g, a) for g in GAP_PARTS[part] for _ in range(blocks) for a in "AB"]


def mode_null(args):
    cost = load_cost(args)
    service, backend, info = setup(args, chip=None if args.fake else cost["backend"])
    rem, _ = usage(service)
    per_arm = fit_null(budget(rem), cost["per_shot_seconds"])
    if not per_arm:
        sys.exit("STOP: the null test does not fit (plan section 6). Nothing was sent.")
    (ca, cb), qubits = compile_same_layout(backend, [NULL.build("A"), NULL.build("B")])
    pubs, _ = interleaved_pubs(ca, cb, per_arm)
    meta = dict(per_arm=per_arm, qubits=qubits, cost_job_id=cost["job_id"], instance=info,
                two_qubit_gates={"A": two_qubit_count(ca), "B": two_qubit_count(cb)})
    run_test(args, backend, service, "null", "NULL TEST", pubs, projected(2 * per_arm, cost["per_shot_seconds"]), meta)


def mode_gap(args):
    if args.part not in GAP_PARTS:
        sys.exit("Give --part 1 (gaps 0 and 300 us) or --part 2 (gaps 20 and 100 us).")
    gaps = GAP_PARTS[args.part]
    cost = load_cost(args)
    service, backend, info = setup(args, chip=None if args.fake else cost["backend"])
    rem, _ = usage(service)
    per_arm = fit_gap(budget(rem), cost["per_shot_seconds"], gaps)
    if not per_arm:
        sys.exit("STOP: this part of the short-gap test does not fit (plan section 6). Nothing was sent.")
    circs, qubits = compile_same_layout(backend, [GAP.build(a, g) for g in gaps for a in "AB"])
    pubs, gates = [], {}
    for i, g in enumerate(gaps):
        ca, cb = circs[2 * i], circs[2 * i + 1]
        gates[f"{g}us_A"], gates[f"{g}us_B"] = two_qubit_count(ca), two_qubit_count(cb)
        pubs += interleaved_pubs(ca, cb, per_arm)[0]
    est = sum(projected(2 * per_arm, cost["per_shot_seconds"], g * 1e-6) for g in gaps)
    meta = dict(per_arm=per_arm, qubits=qubits, cost_job_id=cost["job_id"], instance=info, two_qubit_gates=gates)
    run_test(args, backend, service, "shortgap", f"SHORT-GAP TEST, PART {args.part}", pubs, est, meta, part=args.part)


def mode_retrieve(args):
    """Fetch the result of a test job this project sent, e.g. after Ctrl-C or a lost connection. Free."""
    if args.fake or not args.file:
        sys.exit("Give the job ID:  python run_hardware.py retrieve JOB_ID   (real jobs only)")
    job_id = args.file
    entries = [e for e in ledger(args) if e.get("job_id") == job_id]
    sent = next((e for e in entries if e.get("status") == "sent" and e.get("kind") in ("null", "shortgap")), None)
    if sent is None:
        sys.exit("STOP: this job ID is not a test job in this project's ledger (logs/hardware/ledger.jsonl).")
    if any(e.get("status") == "done" for e in entries):
        sys.exit("This job's result is already recorded; use:  python run_hardware.py analyse FILE.json")
    service, info = connect(args.instance)
    print(f"retrieving job {job_id} (no new job is sent, nothing is used)...")
    return finish(args, service.job(job_id), sent["kind"], sent.get("part"), sent["meta"], info)


# --------------------------------------------------------------------------------------- analysis ---
def fmt_s(x):
    return f"{x:.1f} s" if x is not None and np.isfinite(x) else "not reported (rehearsal)"


def merged(pubs, **sel):
    out = {}
    for p in pubs:
        if all(p[k] == v for k, v in sel.items()):
            for key, c in p["counts"].items():
                out[key] = out.get(key, 0) + c
    return out


def analyse_null(rec):
    (nA, sA, mA), (nB, sB, mB) = (NULL.parse(merged(rec["pubs"], arm=a)) for a in "AB")
    delta, se, ul = NULL.bound(nA, sA, nB, sB)
    print(f"\nNULL TEST on {rec['backend']}{' (rehearsal)' if rec.get('fake') else ''}: {nA:,} + {nB:,} shots, "
          f"chip time {fmt_s(rec['chip_seconds'])}")
    print(f"  P_A(00) = {sA / nA:.5f}   P_B(00) = {sB / nB:.5f}   Delta = {delta:+.5f} ± {se:.5f}  (z = {delta / se:+.2f})")
    print(f"  95% upper limit on eps (presence x coupling model): {ul:.2e}")
    print(f"  Bob's record matches the description: A {mA / nA:.4f}, B {mB / nB:.4f}  (ordinary QM: 0.5 each)")
    if abs(delta / se) >= 5:
        print("  |z| >= 5: a CANDIDATE anomaly only. Plan section 7: replicate before any claim.")
    return delta, se, ul


def analyse_gap(rec):
    print(f"\nSHORT-GAP TEST, part {rec.get('part')}, on {rec['backend']}{' (rehearsal)' if rec.get('fake') else ''}: "
          f"{rec['shots_per_arm']:,} shots per arm per gap, chip time {fmt_s(rec['chip_seconds'])}")
    for g in rec["gaps_us"]:
        r = {a: GAP.analyse(merged(rec["pubs"], gap_us=g, arm=a)) for a in "AB"}
        nA, nB = r["A"]["n"], r["B"]["n"]
        d = r["A"]["p00"] - r["B"]["p00"]
        se = np.sqrt(r["A"]["p00"] * (1 - r["A"]["p00"]) / nA + r["B"]["p00"] * (1 - r["B"]["p00"]) / nB)
        dm = r["A"]["match"] - r["B"]["match"]
        sm = np.sqrt(0.25 / nA + 0.25 / nB)
        g_mem = 2 * (1 - (r["A"]["cal"] + r["B"]["cal"]) / 2)
        print(f"  {g:>3} us: Delta P(00) = {d:+.4f} ± {se:.4f} (z = {d / se:+.2f});  Delta match = {dm:+.4f} ± "
              f"{sm:.4f} (z = {dm / sm:+.2f});  memory channel g = {g_mem:.3f}")
        if abs(d / se) >= 5 or abs(dm / sm) >= 5:
            print("        |z| >= 5: a CANDIDATE anomaly only. Plan section 7: replicate before any claim.")


def mode_analyse(args):
    if not args.file:
        sys.exit("Give the saved JSON file:  python run_hardware.py analyse FILE.json")
    with open(args.file) as f:
        rec = json.load(f)
    (analyse_null if rec["test"] == "null" else analyse_gap)(rec)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["check", "cost", "null", "shortgap", "retrieve", "analyse"])
    ap.add_argument("file", nargs="?", help="JOB_ID for retrieve, FILE.json for analyse")
    ap.add_argument("--part", type=int, help="short-gap part: 1 (gaps 0, 300 us) or 2 (gaps 20, 100 us)")
    ap.add_argument("--instance", help="Open Plan instance CRN (otherwise the saved account's instance)")
    ap.add_argument("--fake", action="store_true", help="rehearse on IBM's simulated chip, locally, at no cost")
    ap.add_argument("--fake-remaining", type=float, default=FREE_SECONDS, help=argparse.SUPPRESS)
    ap.add_argument("--fake-consumed", type=float, default=0.0, help=argparse.SUPPRESS)
    a = ap.parse_args()
    {"check": mode_check, "cost": mode_cost, "null": mode_null, "shortgap": mode_gap,
     "retrieve": mode_retrieve, "analyse": mode_analyse}[a.mode](a)


if __name__ == "__main__":
    main()
