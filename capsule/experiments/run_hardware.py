"""
Run the two small capsule experiments on a real IBM quantum chip, under HARDWARE_PLAN_v2.txt,
without ever spending money.

  python run_hardware.py check              # free: account, plan, remaining time, chip, circuits. No jobs.
  python run_hardware.py cost               # ~4,000 shots (a few seconds) to measure chip time per shot
  python run_hardware.py null               # the A/B null test
  python run_hardware.py shortgap           # the short-gap capsule test
  python run_hardware.py analyse FILE.json  # re-analyse saved raw data, offline

Safeguards (each one stops the script before anything is sent):
  1. The account must name one instance explicitly, and that instance must be on the free Open Plan:
     its plan name must contain "Open" and IBM must report its pricing type as "free". Anything else
     (paygo, paid, trial, subscription, unknown) is refused.
  2. The time a job may use is projected from a cost check measured on the same real chip, conservatively,
     and the job is sent only if it fits inside the remaining free allowance with a 60 s margin. A
     rehearsal (--fake) cost is never used for a real run.
  3. Every job carries max_execution_time, so IBM itself stops it at the cap.
  4. Nothing is sent until you type YES after seeing the projected chip time.

Add --fake to rehearse any mode locally on IBM's simulated Heron chip (no account, no cost). Rehearsal
output goes to logs/hardware/rehearsal/, which git ignores, never to the real results folder.
"""
import argparse, hashlib, json, os, sys, time
from datetime import datetime, timezone
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lab_null_test as NULL                      # noqa: E402
import short_gap_capsule as GAP                   # noqa: E402

PLAN_FILE = os.path.join(HERE, "..", "HARDWARE_PLAN_v2.txt")
REAL_DIR = os.path.join(HERE, "..", "logs", "hardware")
FAKE_DIR = os.path.join(REAL_DIR, "rehearsal")
FREE_SECONDS = 600            # Open Plan: 10 minutes per 28-day rolling window
MARGIN = 60                   # never plan to use the last minute
PUB_SHOTS = 10_000            # shots per pub; arms alternate pub by pub
NULL_SHOTS = 200_000          # per arm (plan section 4)
GAP_SHOTS = 100_000           # per arm per gap (plan section 5)
GAPS_US = [0, 20, 100, 300]
MIN_SHOTS = 50_000            # smallest reduced run the plan allows, per arm (per gap)
COST_SHOTS = 2_000            # per arm in the cost check
SAFETY = 1.5                  # projections are multiplied by this before comparing with the budget
SEED = 7


# ----------------------------------------------------------------------------------------- account ---
def plan_hash():
    with open(PLAN_FILE, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def connect(instance=None):
    """Return (service, info). Refuse anything that is not an explicit Open Plan instance."""
    from qiskit_ibm_runtime import QiskitRuntimeService
    saved = QiskitRuntimeService.saved_accounts()
    if not saved:
        sys.exit("No saved IBM account. Run once:\n  from qiskit_ibm_runtime import QiskitRuntimeService\n"
                 "  QiskitRuntimeService.save_account(channel='ibm_quantum_platform', token='<API key>',\n"
                 "                                    instance='<Open Plan instance CRN>', set_as_default=True)")
    probe = QiskitRuntimeService(instance=instance) if instance else QiskitRuntimeService()
    crn = instance or probe.active_account().get("instance")
    if not crn:
        sys.exit("STOP: the saved account names no instance. Without one, IBM may pick any instance on your\n"
                 "account, including a paid one. Save the account again with instance='<Open Plan CRN>'.")
    entry = next((i for i in probe.instances() if i.get("crn") == crn), None)
    if entry is None:
        sys.exit(f"STOP: instance {crn} was not found on this account.")
    plan, pricing = str(entry.get("plan", "")), str(entry.get("pricing_type", ""))
    print(f"instance: {entry.get('name')}  plan: {plan!r}  pricing: {pricing!r}")
    if "open" not in plan.lower() or pricing.strip().lower() != "free":
        sys.exit("STOP: this instance is not confirmed as the free Open Plan (plan name must contain 'Open' and\n"
                 "pricing must be 'free'). Nothing was sent. Use an Open Plan instance.")
    service = QiskitRuntimeService(instance=crn)
    return service, {"instance_name": entry.get("name"), "plan": plan, "pricing_type": pricing}


def remaining_seconds(service):
    u = service.usage()
    if "usage_remaining_seconds" in u:
        rem = float(u["usage_remaining_seconds"])
    elif "usage_remaining_ru" in u:
        rem = float(u["usage_remaining_ru"]) * 60          # 1 RU = 1 minute of QPU time
    else:
        rem = FREE_SECONDS - float(u.get("usage_consumed_seconds", FREE_SECONDS))
    print(f"free chip time left in this 28-day window: {rem:.0f} s  (raw usage report: {u})")
    return rem


def pick_backend(service, name=None):
    cands = [b for b in service.backends(min_num_qubits=7, dynamic_circuits=True, operational=True,
                                         simulator=False)]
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
    """--fake: IBM's simulated Heron chip, a pretend Open Plan instance with a full allowance."""
    def __init__(self, remaining=FREE_SECONDS):
        self.remaining = remaining

    def usage(self):
        return {"usage_remaining_seconds": self.remaining, "note": "fake"}


def out_dir(args):
    return FAKE_DIR if args.fake else REAL_DIR


def setup(args, chip=None):
    if args.fake:
        from qiskit_ibm_runtime.fake_provider import FakeTorino
        print("REHEARSAL on IBM's simulated chip (FakeTorino): nothing is sent to IBM, nothing is used.")
        return FakeService(args.fake_remaining), FakeTorino(), {"plan": "fake", "pricing_type": "fake"}
    service, info = connect(args.instance)
    return service, pick_backend(service, chip), info


# ---------------------------------------------------------------------------------------- circuits ---
def transpiled(backend, builder, *a):
    from qiskit import transpile
    return transpile(builder(*a), backend, optimization_level=1, seed_transpiler=SEED)


def two_qubit_count(qc):
    ops = qc.count_ops()
    return sum(v for k, v in ops.items() if k in ("cz", "ecr", "cx", "rzz"))


def sampler_for(backend, cap_seconds):
    from qiskit_ibm_runtime import SamplerV2
    s = SamplerV2(mode=backend)
    s.options.max_execution_time = max(1, int(np.ceil(cap_seconds)))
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


def job_seconds(job):
    try:
        u = job.metrics().get("usage", {})
        for k in ("quantum_seconds", "qpu_charge_time_seconds", "seconds"):
            if k in u and u[k] is not None:
                return float(u[k])
    except Exception:
        pass
    try:
        return float(job.usage())
    except Exception:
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


def fit_null(budget, per_shot):
    for per_arm in range(NULL_SHOTS, MIN_SHOTS - 1, -PUB_SHOTS):
        if projected(2 * per_arm, per_shot) <= budget:
            return per_arm
    return None


def fit_gap(budget, per_shot):
    for gaps in ([0, 20, 100, 300], [0, 100, 300], [0, 300]):  # plan section 6: fewer shots first, then drop 20, then 100
        for per_arm in range(GAP_SHOTS, MIN_SHOTS - 1, -PUB_SHOTS):
            cost = sum(projected(2 * per_arm, per_shot, g * 1e-6) for g in gaps)
            if cost <= budget:
                return gaps, per_arm
    return None, None


# ------------------------------------------------------------------------------------------- modes ---
def mode_check(args):
    service, backend, info = setup(args)
    rem = remaining_seconds(service)
    for arm in "AB":
        print(f"null test arm {arm}: {two_qubit_count(transpiled(backend, NULL.build, arm))} two-qubit gates")
    for g in GAPS_US:
        print(f"short-gap {g:>3} us, arm A: {two_qubit_count(transpiled(backend, GAP.build, 'A', g))} two-qubit gates")
    print(f"\nplan: HARDWARE_PLAN_v2.txt sha256 {plan_hash()[:16]}...  Nothing was sent. Next: python run_hardware.py cost")
    return rem


def mode_cost(args):
    service, backend, info = setup(args)
    rem = remaining_seconds(service)
    if rem - MARGIN < 15:
        sys.exit("STOP: less than 75 s of free time left; wait for the 28-day window to roll on.")
    circs = [transpiled(backend, NULL.build, arm) for arm in "AB"]
    cap = 15
    confirm(f"COST CHECK on {getattr(backend, 'name', backend)}: {2 * COST_SHOTS:,} shots of the null-test circuits.\n"
            f"Expected about 1-3 s of chip time; IBM stops it at {cap} s. Free time left: {rem:.0f} s.\n"
            f"These shots only measure cost; they are not part of any result (plan section 3).", args)
    s = sampler_for(backend, cap)
    job = s.run([(c, None, COST_SHOTS) for c in circs])
    print(f"job {job.job_id()} sent; waiting...")
    job.result()
    used = job_seconds(job)
    measured = np.isfinite(used) and used > 0
    if not measured:
        if not args.fake:
            sys.exit(f"STOP: IBM reported no chip time for job {job.job_id()}, so the cost is unknown. Nothing more\n"
                     "will be sent. Check the job's usage on IBM Quantum Platform before trying again.")
        used = 2 * COST_SHOTS * 4e-4               # rehearsal only: an ASSUMED 0.4 ms per shot
    per_shot = used / (2 * COST_SHOTS)             # includes fixed job overhead: errs on the high side
    rec = dict(backend=getattr(backend, "name", "fake"), job_id=job.job_id(), shots=2 * COST_SHOTS,
               chip_seconds=used, per_shot_seconds=per_shot, measured=bool(measured),
               measured_utc=datetime.now(timezone.utc).isoformat(), fake=bool(args.fake))
    os.makedirs(out_dir(args), exist_ok=True)
    with open(os.path.join(out_dir(args), "cost.json"), "w") as f:
        json.dump(rec, f, indent=1)
    budget = rem - used - MARGIN
    null_full = projected(2 * NULL_SHOTS, per_shot)
    gap_full = sum(projected(2 * GAP_SHOTS, per_shot, g * 1e-6) for g in GAPS_US)
    label = "measured" if measured else "ASSUMED for the rehearsal, not measured"
    print(f"\ncost check: {used:.1f} s of chip time ({label}) -> {per_shot * 1e3:.3f} ms per shot (upper estimate)")
    print(f"projected (x{SAFETY} safety): null test {null_full:.0f} s, short-gap test {gap_full:.0f} s; "
          f"free time left after margin: {budget:.0f} s")
    n = fit_null(budget, per_shot)
    print("null test:", f"fits at {n:,} shots per arm" if n else "does not fit in this window")
    if n:
        gaps, per = fit_gap(budget - projected(2 * n, per_shot), per_shot)
        print("short-gap test after it:", f"fits with gaps {gaps} at {per:,} shots per arm" if gaps
              else "does not fit in this window; run it in the next one")


def interleaved_pubs(circ_a, circ_b, per_arm):
    pubs, arms = [], []
    for _ in range(per_arm // PUB_SHOTS):
        pubs += [(circ_a, None, PUB_SHOTS), (circ_b, None, PUB_SHOTS)]
        arms += ["A", "B"]
    return pubs, arms


def run_job(args, backend, service, label, pubs, est):
    rem = remaining_seconds(service)
    if est > rem - MARGIN:
        sys.exit(f"STOP: projected {est:.0f} s exceeds the free time left ({rem:.0f} s) minus the {MARGIN} s margin.")
    cap = min(rem - MARGIN, est)
    shots = sum(p[2] for p in pubs)
    confirm(f"{label} on {getattr(backend, 'name', backend)}: {shots:,} shots in {len(pubs)} alternating pubs.\n"
            f"Projected chip time (with x{SAFETY} safety): {est:.0f} s. IBM stops it at {cap:.0f} s.\n"
            f"Free time left: {rem:.0f} s. The Open Plan is free; this cannot be charged.", args)
    s = sampler_for(backend, cap)
    job = s.run(pubs)
    print(f"job {job.job_id()} sent; waiting (queue times vary)...")
    res = job.result()
    return job, res, cap


def mode_null(args):
    cost = load_cost(args)
    service, backend, info = setup(args, chip=None if args.fake else cost["backend"])
    per_arm = fit_null(remaining_seconds(service) - MARGIN, cost["per_shot_seconds"])
    if not per_arm:
        sys.exit("STOP: the null test does not fit in the free time left (plan section 6). Try after the window rolls.")
    ca, cb = (transpiled(backend, NULL.build, arm) for arm in "AB")
    pubs, arms = interleaved_pubs(ca, cb, per_arm)
    job, res, cap = run_job(args, backend, service, "NULL TEST", pubs,
                            projected(2 * per_arm, cost["per_shot_seconds"]))
    counts = [counts_from(res[i], pubs[i][0]) for i in range(len(pubs))]
    rec = dict(test="null", plan_sha256=plan_hash(), backend=getattr(backend, "name", "fake"), job_id=job.job_id(),
               fake=bool(args.fake), chip_seconds=job_seconds(job), max_execution_time=cap,
               shots_per_arm=per_arm, pub_shots=PUB_SHOTS, transpile_seed=SEED,
               two_qubit_gates={"A": two_qubit_count(ca), "B": two_qubit_count(cb)},
               layout={"A": str(ca.layout.final_index_layout()) if ca.layout else None,
                       "B": str(cb.layout.final_index_layout()) if cb.layout else None},
               finished_utc=datetime.now(timezone.utc).isoformat(), instance=info,
               cost_job_id=cost["job_id"], pubs=[{"arm": a, "counts": c} for a, c in zip(arms, counts)])
    analyse_null(rec)
    save("null", rec, args)


def mode_gap(args):
    cost = load_cost(args)
    service, backend, info = setup(args, chip=None if args.fake else cost["backend"])
    gaps, per_arm = fit_gap(remaining_seconds(service) - MARGIN, cost["per_shot_seconds"])
    if not gaps:
        sys.exit("STOP: the short-gap test does not fit in the free time left (plan section 6).")
    pubs, meta, gates, layouts = [], [], {}, {}
    for g in gaps:
        ca, cb = transpiled(backend, GAP.build, "A", g), transpiled(backend, GAP.build, "B", g)
        for arm, c in (("A", ca), ("B", cb)):
            gates[f"{g}us_{arm}"] = two_qubit_count(c)
            layouts[f"{g}us_{arm}"] = str(c.layout.final_index_layout()) if c.layout else None
        p, arms = interleaved_pubs(ca, cb, per_arm)
        pubs += p; meta += [(g, a) for a in arms]
    est = sum(projected(2 * per_arm, cost["per_shot_seconds"], g * 1e-6) for g in gaps)
    job, res, cap = run_job(args, backend, service, "SHORT-GAP TEST", pubs, est)
    rec = dict(test="shortgap", plan_sha256=plan_hash(), backend=getattr(backend, "name", "fake"),
               job_id=job.job_id(), fake=bool(args.fake), chip_seconds=job_seconds(job), max_execution_time=cap,
               gaps_us=gaps, shots_per_arm=per_arm, pub_shots=PUB_SHOTS, transpile_seed=SEED,
               two_qubit_gates=gates, layout=layouts, cost_job_id=cost["job_id"],
               finished_utc=datetime.now(timezone.utc).isoformat(), instance=info,
               pubs=[{"gap_us": g, "arm": a, "counts": counts_from(res[i], pubs[i][0])}
                     for i, (g, a) in enumerate(meta)])
    analyse_gap(rec)
    save("shortgap", rec, args)


# --------------------------------------------------------------------------------------- analysis ---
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
          f"chip time {rec['chip_seconds']:.1f} s")
    print(f"  P_A(00) = {sA / nA:.5f}   P_B(00) = {sB / nB:.5f}   Delta = {delta:+.5f} ± {se:.5f}  (z = {delta / se:+.2f})")
    print(f"  95% upper limit on eps (presence x coupling model): {ul:.2e}")
    print(f"  Bob's record matches the description: A {mA / nA:.4f}, B {mB / nB:.4f}  (ordinary QM: 0.5 each)")
    if abs(delta / se) >= 5:
        print("  |z| >= 5: a CANDIDATE anomaly only. Plan section 7: replicate before any claim.")
    return delta, se, ul


def analyse_gap(rec):
    print(f"\nSHORT-GAP TEST on {rec['backend']}{' (rehearsal)' if rec.get('fake') else ''}, "
          f"{rec['shots_per_arm']:,} shots per arm per gap, chip time {rec['chip_seconds']:.1f} s")
    for g in rec["gaps_us"]:
        r = {a: GAP.analyse(merged(rec["pubs"], gap_us=g, arm=a)) for a in "AB"}
        n = rec["shots_per_arm"]
        d = r["A"]["p00"] - r["B"]["p00"]
        se = np.sqrt(sum(r[a]["p00"] * (1 - r[a]["p00"]) for a in "AB") / n)
        dm = r["A"]["match"] - r["B"]["match"]
        g_mem = 2 * (1 - (r["A"]["cal"] + r["B"]["cal"]) / 2)
        sm = np.sqrt(0.5 / n)
        print(f"  {g:>3} us: Delta P(00) = {d:+.4f} ± {se:.4f} (z = {d / se:+.2f});  Delta match = {dm:+.4f} ± "
              f"{sm:.4f} (z = {dm / sm:+.2f});  memory channel g = {g_mem:.3f}")
        if abs(d / se) >= 5 or abs(dm / sm) >= 5:
            print("        |z| >= 5: a CANDIDATE anomaly only. Plan section 7: replicate before any claim.")


def mode_analyse(args):
    with open(args.file) as f:
        rec = json.load(f)
    (analyse_null if rec["test"] == "null" else analyse_gap)(rec)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["check", "cost", "null", "shortgap", "analyse"])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--instance", help="Open Plan instance CRN (otherwise the saved account's instance)")
    ap.add_argument("--fake", action="store_true", help="rehearse on IBM's simulated chip, locally, at no cost")
    ap.add_argument("--fake-remaining", type=float, default=FREE_SECONDS, help=argparse.SUPPRESS)
    a = ap.parse_args()
    {"check": mode_check, "cost": mode_cost, "null": mode_null, "shortgap": mode_gap,
     "analyse": mode_analyse}[a.mode](a)


if __name__ == "__main__":
    main()
