"""
Helpers for the automatic scoring of forward v2 batches (.github/workflows/v2-batches.yml).

  python automation/v2_batch.py next                       # which batch is next, and is it due? (JSON)
  python automation/v2_batch.py curby-check FIRST LAST     # exit 0: CURBy-Q published nothing from FIRST on
  python automation/v2_batch.py check-file NIST_FILE       # exit 0: the daily file is complete and plausible
  python automation/v2_batch.py record RESULT_JSON         # add a scored batch to v2_scored.json and RESULTS.md
  python automation/v2_batch.py void BATCH "REASON"        # record a claimed batch that could not be scored properly

Run from the capsule folder. Nothing here scores anything: scoring is header_inbox.py's "batch" mode, which
refuses a batch that is early, out of order or already scored.
"""
import json, os, sys, urllib.error
from datetime import date, datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CAPSULE = os.path.dirname(HERE)
sys.path.insert(0, CAPSULE)

RECORD = os.path.join(CAPSULE, "v2_scored.json")
RESULTS = os.path.join(CAPSULE, "RESULTS.md")
NEEDS_HUMAN, UNREACHABLE = 2, 3


def next_batch(record_path=RECORD, today=None):
    from header_inbox import batch_range
    with open(record_path) as f:
        rec = json.load(f)
    name = f"F{len(rec['batches']) + 1}"
    first, last = batch_range(name)
    today = today or datetime.now(timezone.utc).date()
    return {"batch": name, "first": first.isoformat(), "last": last.isoformat(), "due": today > last}


def latest_curby_day(base_url="https://api.entwine.me"):
    """UTC day of the newest CURBy-Q pulse, or None if the beacon cannot be read."""
    import fetch_curby
    try:
        latest = fetch_curby.get(f"{base_url}/curbyq/round/latest", tries=3)
    except (fetch_curby.Failed, urllib.error.URLError, ValueError):
        return None
    stamps = [fetch_curby.content(p).get("payload", {}).get("timestamp") for p in latest or []]
    stamps = [s for s in stamps if isinstance(s, str)]
    if not stamps:
        return None
    days = []
    for s in stamps:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
        t = t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)
        days.append(t.date())
    return max(days)


def curby_decision(latest_day, first):
    """0: nothing from CURBy-Q in or after the batch (score NIST only); NEEDS_HUMAN: it published
    something on or after the batch's first day; UNREACHABLE: its state is unknown."""
    if latest_day is None:
        return UNREACHABLE
    return 0 if latest_day < date.fromisoformat(first) else NEEDS_HUMAN


def check_file(path):
    """(days, days with a header, days for which the beacon returned nothing at all). Exits non-zero
    if the file is incomplete or inconsistent (header_inbox.check_complete)."""
    import header_inbox
    records = header_inbox.load(path)
    header_inbox.check_complete(path, records)        # exits non-zero on any problem
    _, days, with_header, nothing = header_inbox.plausible(records)
    return days, with_header, nothing


def plausible(days, with_header, nothing):
    """Same rule as header_inbox.plausible, from the counts."""
    return nothing == 0 and 2 * with_header >= days


def dump_record(rec):
    """v2_scored.json in its fixed layout: one line per entry, so a new batch is a one-line diff."""
    lines = ["{", f'  "note": {json.dumps(rec["note"], ensure_ascii=False)},',
             f'  "run4": {json.dumps(rec["run4"])},', '  "batches": [']
    lines += [f"    {json.dumps(b)}" + ("," if i < len(rec["batches"]) - 1 else "")
              for i, b in enumerate(rec["batches"])]
    lines += ["  ]", "}"]
    return "\n".join(lines) + "\n"


def results_section(s):
    """Text of the RESULTS.md section for a scored batch, from header_inbox's JSON summary."""
    rows = "\n".join(f"| {x['source']} | {x['N']:,} | {x['K']} | {x['N'] * 2 ** -16:.4f} | {x['p']:.3g} | "
                     f"{x['z']:+.2f} |" for x in s["sources"])
    c, pooled = s["controls"], s["pooled"]
    word = {"null": "Null.", "evidence": "3σ evidence: to be tested on the next batch (CONVENTION_v2.txt, section 6).",
            "candidate": "5σ candidate: not a detection; it must replicate on the next batch, on the other source "
                         "and in a blinded rerun (CONVENTION_v2.txt, section 6)."}[s["level"]]
    return f"""## Forward batch {s['batch']}: {s['first']} to {s['last']} (convention v2, scored automatically)

Downloaded and scored once by the `v2-batches` GitHub workflow, after the batch ended, under
[SCHEDULE_v2.txt](SCHEDULE_v2.txt) and the clarification above. Console output:
[logs/v2_{s['batch']}_console.txt](logs/v2_{s['batch']}_console.txt); data: `data/v2/nist_{s['batch']}.jsonl`.

| Source | Days with a header | Exact matches K | Chance expects | Exact p | Header-bit z |
|---|---|---|---|---|---|
{rows}

Controls: mean K {c['K_mean']:.3f}, header-bit z {c['z_mean']:+.2f} ± {c['z_sd']:.2f}.
All v2 days scored so far (run 4 and {', '.join(pooled['batches'])}): N = {pooled['N']:,}, K = {pooled['K']},
p = {pooled['p']:.3g}.

**Result.** {word}

"""


REPO = "bojackfromthefuture-stack/bo-j"
# lines header_inbox.py prints only once a batch has a result
RESULT_MARKERS = ("=== all v2 days scored so far", "for v2_scored.json:", "[both] headers N =", "headers N =")


def log_shows_result(text):
    """True if a scoring log contains any line the scorer prints only once a batch has a result."""
    return any(m in text for m in RESULT_MARKERS)


def prior_result(name, repo=REPO):
    """Why NAME may not be voided, or None. Reads GitHub's public API (no account needed): a result recorded
    on branch results/NAME, or an issue of the workflow saying NAME was scored. Raises if GitHub cannot be read."""
    import urllib.request
    def get(url):
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as f:
                return json.load(f)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
    api = f"https://api.github.com/repos/{repo}"
    if get(f"{api}/contents/capsule/data/v2/result_{name}.json?ref=results/{name}") is not None:
        return (f"a result for {name} is on branch results/{name} (data/v2/result_{name}.json): it stands. Record it "
                f"with 'v2_batch.py record' if it is not recorded yet, and merge that branch's pull request.")
    log = get(f"{api}/contents/capsule/logs/v2_{name}_console.txt?ref=results/{name}")
    if log is not None:
        import base64
        text = base64.b64decode(log.get("content", "")).decode("utf-8", "replace") if log.get("content") else None
        if text is None or log_shows_result(text):
            return (f"branch results/{name} holds a scoring log (logs/v2_{name}_console.txt) that shows a result, or "
                    f"could not be read: that result stands and is recorded; it is never voided.")
    page = 1
    while True:
        issues = get(f"{api}/issues?state=all&creator=github-actions%5Bbot%5D&per_page=100&page={page}") or []
        for i in issues:
            if i.get("title", "").startswith(f"Forward batch {name} scored"):
                return (f"issue #{i.get('number')} says {name} was scored: its result stands. Recover it from branch "
                        f"results/{name} (data/v2/result_{name}.json) or that run's artifact v2-{name}-scoring "
                        f"({name}.json, kept 90 days) and record it with 'v2_batch.py record'.")
        if len(issues) < 100:
            return None
        page += 1


def void(name, reason, record_path=RECORD, results_path=RESULTS, checker=prior_result):
    """Record batch NAME as void: it was claimed but no result was produced (for example the run failed after
    the claim and before scoring finished). The batch is used up: it is never scored, it is left out of every
    pooled result, and the next batch can go ahead. A batch with a result, recorded on its branch or reported
    in the workflow's issue, cannot be voided: that result stands. Meant for a pull request a person reviews."""
    from header_inbox import batch_range
    reason = " ".join(reason.split())
    if len(reason) < 10:
        sys.exit("give a reason of at least a few words; it is published")
    with open(record_path) as f:
        rec = json.load(f)
    if any(b["batch"] == name for b in rec["batches"]):
        sys.exit(f"{name} is already in {record_path}")
    if name != f"F{len(rec['batches']) + 1}":
        sys.exit(f"{name} is out of order; the next batch is F{len(rec['batches']) + 1}")
    try:
        why = checker(name)
    except Exception as e:
        sys.exit(f"cannot check GitHub for an existing {name} result ({e}); nothing was voided. Try again later.")
    if why:
        sys.exit(f"{name} cannot be voided: {why}")
    first, last = batch_range(name)
    rec["batches"].append({"batch": name, "first": first.isoformat(), "last": last.isoformat(), "void": True,
                           "reason": reason})
    with open(record_path, "w") as f:
        f.write(dump_record(rec))
    with open(results_path) as f:
        text = f.read()
    section = (f"## Forward batch {name}: {first} to {last} (void)\n\nThis batch was claimed but produced no "
               f"result, so it is recorded as void: it is never scored, and it is left out of every pooled result. "
               f"Reason: {reason}\nIts branch `results/{name}`, if it was created, stays public (it cannot be "
               f"deleted).\n\n")
    marker = "## Reproduce"
    if marker not in text:
        sys.exit(f"{results_path} has no '{marker}' section to insert before")
    with open(results_path, "w") as f:
        f.write(text.replace(marker, section + marker, 1))


def record(summary_path, record_path=RECORD, results_path=RESULTS):
    with open(summary_path) as f:
        s = json.load(f)
    with open(record_path) as f:
        rec = json.load(f)
    if any(b["batch"] == s["batch"] for b in rec["batches"]):
        sys.exit(f"{s['batch']} is already in {record_path}")
    if s["batch"] != f"F{len(rec['batches']) + 1}":
        sys.exit(f"{s['batch']} is out of order; the next batch is F{len(rec['batches']) + 1}")
    rec["batches"].append({"batch": s["batch"], "first": s["first"], "last": s["last"], "N": s["N"], "K": s["K"]})
    with open(record_path, "w") as f:
        f.write(dump_record(rec))
    with open(results_path) as f:
        text = f.read()
    marker = "## Reproduce"
    if marker not in text:
        sys.exit(f"{results_path} has no '{marker}' section to insert before")
    with open(results_path, "w") as f:
        f.write(text.replace(marker, results_section(s) + marker, 1))


def main(argv):
    if len(argv) == 2 and argv[1] == "next":
        print(json.dumps(next_batch()))
    elif len(argv) == 4 and argv[1] == "curby-check":
        day = latest_curby_day()
        code = curby_decision(day, argv[2])
        print({0: f"CURBy-Q: newest pulse {day}, before {argv[2]}: this batch is NIST only",
               NEEDS_HUMAN: f"CURBy-Q published on {day}, inside or after {argv[2]}..{argv[3]}: a person must "
                            f"add its days (SCHEDULE_v2.txt, section 4) before this batch is scored",
               UNREACHABLE: "CURBy-Q could not be read: its days cannot be ruled out, so nothing is scored"}[code])
        sys.exit(code)
    elif len(argv) == 3 and argv[1] == "check-file":
        n, h, nothing = check_file(argv[2])
        print(f"{argv[2]}: {n} days, {h} with a header, {nothing} with no answer from the beacon")
        if not plausible(n, h, nothing):
            print("not plausible as beacon data (a day with no answer at all, or fewer than half the days with "
                  "a header): a person must look before this batch is claimed; nothing is scored")
            sys.exit(NEEDS_HUMAN)
    elif len(argv) == 3 and argv[1] == "record":
        record(argv[2])
    elif len(argv) == 4 and argv[1] == "void":
        void(argv[2], argv[3])
        print(f"{argv[2]} recorded as void in v2_scored.json and RESULTS.md; commit both in a pull request.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
