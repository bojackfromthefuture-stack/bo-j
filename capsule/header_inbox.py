"""
Score daily 16-bit headers under CONVENTION_v2.txt.

  python header_inbox.py simulate                                   # check the statistics on synthetic headers
  python header_inbox.py score nist_daily.jsonl curbyq.jsonl        # run 4: every day to 2 Dec 2026 (done)
  python header_inbox.py batch F1 nist_F1.jsonl -                   # a forward batch (SCHEDULE_v2.txt), once
  python header_inbox.py batch F1 nist_F1.jsonl - F1.json           # the same, also writing a JSON summary

Inputs are JSON-lines files with "timeStamp" and "outputValue" (512-bit hex) per record:
  nist_daily.jsonl   from fetch_daily_nist.py: one pulse per day (records with "noHeader" are skipped)
  curbyq.jsonl       from fetch_curby.py: every CURBy-Q randomness pulse; the earliest of each UTC day is used
Either file may be left out with "-". A batch is scored only after its last day has ended (UTC), only in order, and
only once: v2_scored.json (in the repository) lists what has been scored, and a local NIST_FILE.scored marks it here.
"""
import hashlib, json, os, sys
from datetime import date, datetime, timedelta, timezone
import numpy as np
from scipy.stats import binom

SALT2 = "ENTANGLEMENT-TIME-CAPSULE/v2"
BITS = 16
P_HDR = 2.0 ** -BITS
SOURCES = ("NIST-beacon-2.0", "CURBy-Q")


def target(source, day, salt=SALT2):
    h = hashlib.sha512(f"{salt}|{source}|{day}".encode("utf-8")).digest()
    return int.from_bytes(h[:2], "big")


def header(hexvalue):
    raw = bytes.fromhex(hexvalue)
    if len(raw) != 64:
        raise ValueError(f"an output must be 512 bits (64 bytes); got {len(raw)} bytes")
    return int.from_bytes(raw[:2], "big")


def utc(ts):
    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def daily_headers(records):
    """{day: header} from records, keeping the earliest record of each UTC day."""
    best = {}
    for r in records:
        if r.get("noHeader"):
            continue
        t = utc(r["timeStamp"])
        day = t.strftime("%Y-%m-%d")
        if day not in best or t < best[day][0]:
            best[day] = (t, header(r["outputValue"]))
    return {d: h for d, (t, h) in best.items()}


def counts(headers, source, salt=SALT2):
    """(K full matches, M matching bits, N headers)."""
    K = M = 0
    for day, h in headers.items():
        x = h ^ target(source, day, salt)
        K += x == 0
        M += BITS - bin(x).count("1")
    return K, M, len(headers)


def stats(K, M, N):
    p = binom.sf(K - 1, N, P_HDR) if K > 0 else 1.0
    z = (M - BITS / 2 * N) / np.sqrt(BITS / 4 * N) if N else float("nan")
    return p, z


def analyse(by_source, n_controls=200):
    rows, KT, MT, NT = [], 0, 0, 0
    ctrlK, ctrlM = np.zeros(n_controls, int), np.zeros(n_controls, int)
    salts = [os.urandom(16).hex() for _ in range(n_controls)]       # fresh, never stored
    for source, headers in by_source.items():
        K, M, N = counts(headers, source)
        rows.append((source, K, M, N) + stats(K, M, N))
        KT, MT, NT = KT + K, MT + M, NT + N
        for i, s in enumerate(salts):
            k, m, _ = counts(headers, source, s)
            ctrlK[i] += k; ctrlM[i] += m
    p, z = stats(KT, MT, NT)
    zc = (ctrlM - BITS / 2 * NT) / np.sqrt(BITS / 4 * NT)
    return dict(rows=rows, K=KT, M=MT, N=NT, p=p, z=z, expected=NT * P_HDR,
                ctrl_K_mean=ctrlK.mean(), ctrl_K_share=(np.sum(ctrlK >= KT) + 1) / (n_controls + 1),
                ctrl_z=(zc.mean(), zc.std(ddof=1)), ctrl_z_share=(np.sum(zc >= z) + 1) / (n_controls + 1))


def report(r):
    for source, K, M, N, p, z in r["rows"]:
        print(f"[{source}] headers N = {N:,}: full matches K = {K}  (chance expects {N * P_HDR:.3f}, p = {p:.3g});  "
              f"header bits z = {z:+.2f}")
    lvl = "5-sigma CANDIDATE (replicate first)" if r["p"] <= 2.87e-7 else \
          "3-sigma evidence (test later days)" if r["p"] <= 1.35e-3 else "null"
    print(f"[both] headers N = {r['N']:,}: K = {r['K']} full matches (chance expects {r['expected']:.3f}), "
          f"p = {r['p']:.3g} -> {lvl}")
    print(f"       header bits z = {r['z']:+.2f};  controls: K mean {r['ctrl_K_mean']:.3f}, share >= real "
          f"{r['ctrl_K_share']:.3f};  z {r['ctrl_z'][0]:+.2f} ± {r['ctrl_z'][1]:.2f}, share >= real {r['ctrl_z_share']:.3f}")


def load(path):
    if path == "-":
        return []
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def check_complete(path, records):
    """A daily file from fetch_daily_nist.py must hold every day of its saved range, each once."""
    rng = path + ".range"
    if not os.path.exists(rng):
        sys.exit(f"{path}: no {rng} next to it, so it cannot be checked as complete. Use fetch_daily_nist.py's file.")
    with open(rng) as f:
        r = json.load(f)
    days = [x["day"] for x in records]
    d0, d1 = date.fromisoformat(r["first"]), date.fromisoformat(r["last"])
    want = {(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)}
    if len(days) != len(set(days)):
        sys.exit(f"{path}: some days appear twice; do not score it, report this.")
    if set(days) != want:
        sys.exit(f"{path}: {len(want - set(days))} days of {r['first']}..{r['last']} are missing. "
                 f"Run fetch_daily_nist.py again (same command) before scoring.")
    for x in records:
        if not x.get("noHeader") and utc(x["timeStamp"]).strftime("%Y-%m-%d") != x["day"]:
            sys.exit(f"{path}: the pulse saved for {x['day']} is from {x['timeStamp']}; do not score it, report this.")


RECORD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v2_scored.json")


def plausible(records):
    """A daily download is scored only if it looks like real beacon data: no day for which the beacon
    returned nothing at all (an API change, or a beacon silent since then), and at least half the days
    with a header. Returns (ok, days, days with a header, days with no answer)."""
    days = len(records)
    with_header = sum(1 for r in records if not r.get("noHeader"))
    nothing = sum(1 for r in records if r.get("noHeader") and r.get("returned") is None)
    return (nothing == 0 and 2 * with_header >= days), days, with_header, nothing


def batch_range(name):
    """(first, last) days of forward batch F1, F2, ... (SCHEDULE_v2.txt, section 2)."""
    if not (name[:1] == "F" and name[1:].isdigit() and int(name[1:]) >= 1):
        raise ValueError(f"batch names are F1, F2, ...; got {name!r}")
    k = int(name[1:])
    if k == 1:
        return date(2026, 12, 3), date(2027, 2, 28)
    m = 2027 * 12 + 2 + 3 * (k - 2)                 # months counted from year 0; 2027*12+2 is March 2027
    first = date(m // 12, m % 12 + 1, 1)
    m += 3
    return first, date(m // 12, m % 12 + 1, 1) - timedelta(days=1)


def in_range(headers, first, last):
    return {d: h for d, h in headers.items() if first.isoformat() <= d <= last.isoformat()}


def score_batch(name, nist_path, curby_path, today=None, record_path=RECORD, json_out=None):
    first, last = batch_range(name)
    today = today or datetime.now(timezone.utc).date()
    if today <= last:
        sys.exit(f"{name} runs {first} to {last}; it can be scored only after {last} has ended (UTC).")
    with open(record_path) as f:
        rec = json.load(f)
    done = [b["batch"] for b in rec["batches"]]
    if name in done:
        sys.exit(f"{name} has already been scored (v2_scored.json). A batch is scored once.")
    if name != f"F{len(done) + 1}":
        sys.exit(f"batches are scored in order; the next one is F{len(done) + 1}.")
    if os.path.exists(nist_path + ".scored"):
        sys.exit(f"{nist_path}.scored exists: this file was already scored here. A batch is scored once.")
    nist = load(nist_path)
    check_complete(nist_path, nist)
    ok, n_days, n_hdr, n_none = plausible(nist)
    if not ok:
        sys.exit(f"{nist_path}: {n_days} days, {n_hdr} with a header, {n_none} with no answer from the beacon. That "
                 f"does not look like real beacon data (a day with no answer at all, or fewer than half the days "
                 f"with a header). Nothing was scored; a person must look first.")
    with open(nist_path + ".range") as f:
        r = json.load(f)
    if (r["first"], r["last"]) != (first.isoformat(), last.isoformat()):
        sys.exit(f"{nist_path} covers {r['first']}..{r['last']}, but {name} is {first}..{last}. Download it with:\n"
                 f"  python fetch_daily_nist.py --first {first} --last {last} --out nist_{name}.jsonl")
    by = {"NIST-beacon-2.0": daily_headers(nist)}
    curby = in_range(daily_headers(load(curby_path)), first, last) if curby_path != "-" else {}
    if curby:
        by["CURBy-Q"] = curby
    with open(nist_path + ".scored", "w") as f:
        f.write(datetime.now(timezone.utc).isoformat() + "\n")
    print(f"=== {name}: {first} to {last} (forward batch {len(done) + 1}, SCHEDULE_v2.txt)")
    res = analyse(by)
    report(res)
    scored = [b for b in rec["batches"] if not b.get("void")]          # void batches carry no data
    N = rec["run4"]["N"] + sum(b["N"] for b in scored) + res["N"]
    K = rec["run4"]["K"] + sum(b["K"] for b in scored) + res["K"]
    p = binom.sf(K - 1, N, P_HDR) if K > 0 else 1.0
    pooled_names = ", ".join([b["batch"] for b in scored] + [name])
    print(f"=== all v2 days scored so far (run 4 and {pooled_names}; void batches left out): N = {N:,}, K = {K}, "
          f"chance expects {N * P_HDR:.3f}, p = {p:.3g}")
    print("for v2_scored.json: " + json.dumps({"batch": name, "first": first.isoformat(), "last": last.isoformat(),
                                               "N": res["N"], "K": int(res["K"])}))
    if json_out:
        level = ("candidate" if res["p"] <= 2.87e-7 else "evidence" if res["p"] <= 1.35e-3 else "null")
        summary = {"batch": name, "first": first.isoformat(), "last": last.isoformat(),
                   "N": int(res["N"]), "K": int(res["K"]), "p": float(res["p"]), "z": float(res["z"]),
                   "expected": float(res["expected"]), "level": level,
                   "sources": [{"source": r[0], "K": int(r[1]), "N": int(r[3]), "p": float(r[4]),
                                "z": float(r[5])} for r in res["rows"]],
                   "controls": {"K_mean": float(res["ctrl_K_mean"]), "K_share": float(res["ctrl_K_share"]),
                                "z_mean": float(res["ctrl_z"][0]), "z_sd": float(res["ctrl_z"][1]),
                                "z_share": float(res["ctrl_z_share"])},
                   "pooled": {"N": int(N), "K": int(K), "p": float(p),
                              "batches": [b["batch"] for b in scored] + [name]}}
        with open(json_out, "w") as f:
            json.dump(summary, f, indent=1)
    return res


def simulate(n_days=3300, filled=0, seed=1):
    rng = np.random.default_rng(seed)
    days = [f"day{i:05d}" for i in range(n_days)]
    hdrs = {d: int(rng.integers(0, 2 ** BITS)) for d in days}
    for d in rng.choice(days, size=filled, replace=False):
        hdrs[d] = target("SIM", d)
    return {"SIM": hdrs}


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "simulate"
    if mode == "simulate":
        for filled in (0, 2, 4):
            print(f"--- simulated {3300:,} days, sender sets {filled} headers")
            report(analyse(simulate(filled=filled, seed=filled + 1), n_controls=100))
    elif mode == "score":
        nist, curby = load(sys.argv[2]), load(sys.argv[3])
        by = {}
        if nist:
            check_complete(sys.argv[2], nist)
            by["NIST-beacon-2.0"] = daily_headers(nist)
        if curby:
            by["CURBy-Q"] = daily_headers(curby)
        report(analyse(by))
    elif mode == "batch" and len(sys.argv) in (5, 6):
        score_batch(sys.argv[2], sys.argv[3], sys.argv[4], json_out=sys.argv[5] if len(sys.argv) == 6 else None)
    else:
        sys.exit(__doc__)
