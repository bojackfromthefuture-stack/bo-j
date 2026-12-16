"""
CURBy-Q part of the copies that CONVENTION_v3.txt section 5 requires. Standard library only.

  python copy_curbyq.py fetch                 # download every pulse of the chain, raw, into curbyq_raw/ (resumable)
  python copy_curbyq.py runs                  # verify every pulse and the whole chain, then write each day's
                                              #   first-pulse proof run to curbyq_runs.json
  python copy_curbyq.py verify curbyq_runs.json   # check a runs file offline, as section 5 asks
  python copy_curbyq.py verify curbyq_runs.json --compare curbyq.jsonl   # and against run 2's headers

fetch stores each round exactly as the Twine API serves it, plus the chain record and any pulse that no round
holds. It can be stopped (Ctrl-C) and rerun. The raw folder is the full chain (about 85,000 pulses); keep it,
it is the only copy outside CURBy's own servers. runs checks every pulse's CID and RS256 signature against the
chain record (twine_verify.py), that indices run 0, 1, 2, ... without a gap, and that each pulse's links[0] is
the CID of the pulse before. For each UTC day D with a "randomness" pulse it then keeps the run from the last
pulse dated before D (or from index 0, if that is dated on D) to the first randomness pulse dated on D, which
proves that pulse is the day's header (CONVENTION_v2.txt section 2).
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import twine_verify as tv  # noqa: E402

CHAIN_CID = "bafyriqhijw5soalbtppuwwjbskfiriqy6swa5qd5trgbzx4nypnu7mp7iyhx7m2iin2nxnglmngvjgirzb7bvlisxq3uygoik7ozbybxnftiw"
BASE_URL = "https://api.entwine.me"
FORMAT = "bo-j CURBy-Q day runs v1"


class Failed(Exception):
    pass


def get_raw(url, tries=6):
    """The response body as text, exactly as served; None for 404."""
    err = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                       "User-Agent": "entanglement-time-capsule/1"})
            with urllib.request.urlopen(req, timeout=30) as f:
                return f.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:
            err = e
        time.sleep(min(60, 2 ** k))
    raise Failed(f"{url}: {err}")


def content(obj):
    return obj["data"]["content"]


# ---- fetch ----
def cmd_fetch(a):
    os.makedirs(a.raw, exist_ok=True)
    chain_path = os.path.join(a.raw, "chain.json")
    if not os.path.exists(chain_path):
        body = get_raw(f"{a.base_url}/chains/{a.chain}")
        tv.check_chain_record(json.loads(body), a.chain)
        with open(chain_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(body.rstrip("\n") + "\n")
    rounds_path = os.path.join(a.raw, "rounds.jsonl")
    for path in (rounds_path, os.path.join(a.raw, "pulses.jsonl")):
        drop_partial_line(path)
    done = set()
    if os.path.exists(rounds_path):
        with open(rounds_path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    done.add(json.loads(line)["round"])
    last = a.last
    if last is None:
        latest = json.loads(get_raw(f"{a.base_url}/curbyq/round/latest"))
        last = max(content(p)["payload"]["round"] for p in latest)
    todo = [n for n in range(a.first, last + 1) if n not in done]
    print(f"rounds {a.first}-{last}: {len(done)} already saved, {len(todo)} to fetch", flush=True)
    lock, failed, t0 = threading.Lock(), [], time.time()
    with open(rounds_path, "a", encoding="utf-8", newline="\n") as fo, ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(get_raw, f"{a.base_url}/curbyq/round/{n}"): n for n in todo}
        for k, fut in enumerate(as_completed(futs), 1):
            n = futs[fut]
            try:
                body = fut.result()
            except Failed as e:
                failed.append(n)
                print(f"  skipped for now: {e}", flush=True)
                continue
            pulses = json.loads(body) if body else []
            if any(content(p)["payload"].get("round") != n for p in pulses):
                ex.shutdown(wait=False, cancel_futures=True)
                sys.exit(f"stopped: round {n} holds a pulse of another round; report this")
            with lock:
                fo.write(json.dumps({"round": n, "body": body}, separators=(",", ":")) + "\n")
                fo.flush()
            if k % 500 == 0 or k == len(todo):
                rate = k / (time.time() - t0)
                print(f"  {k}/{len(todo)}  ({rate:.1f}/s, ~{(len(todo) - k) / rate / 60:.0f} min left)", flush=True)
    if failed:
        sys.exit(f"{len(failed)} rounds could not be fetched; run the same command again")
    # pulses that no round holds
    have = {content(p)["index"] for p in iter_pulses(a.raw)}
    top = max(have)
    missing = [i for i in range(top + 1) if i not in have]
    print(f"{len(have)} pulses saved, indices 0-{top}; {len(missing)} not in any round", flush=True)
    if missing:
        with open(os.path.join(a.raw, "pulses.jsonl"), "a", encoding="utf-8", newline="\n") as fo:
            for i in missing:
                body = get_raw(f"{a.base_url}/chains/{a.chain}/pulses/{i}")
                if body is None:
                    print(f"  pulse {i}: not found on the API", flush=True)
                    continue
                fo.write(json.dumps({"index": i, "body": body}, separators=(",", ":")) + "\n")
    print("fetch complete; next: python copy_curbyq.py runs")


def iter_pulses(raw):
    """Every pulse saved in the raw folder, one at a time (a pulse may appear twice)."""
    with open(os.path.join(raw, "rounds.jsonl"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                body = json.loads(line)["body"]
                yield from (json.loads(body) if body else [])
    extra = os.path.join(raw, "pulses.jsonl")
    if os.path.exists(extra):
        with open(extra, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield json.loads(json.loads(line)["body"])


def drop_partial_line(path):
    """A run stopped mid-write can leave half a line at the end; cut it (that round is fetched again)."""
    if not os.path.exists(path):
        return
    with open(path, "rb+") as f:
        data = f.read()
        if data and not data.endswith(b"\n"):
            f.truncate(data.rfind(b"\n") + 1)
            print(f"{path}: removed an unfinished last line", flush=True)


def load_pulses(raw):
    """All pulses by index; for small folders and tests (the full chain is better streamed by build_runs)."""
    by_index = {}
    for obj in iter_pulses(raw):
        i = content(obj)["index"]
        if i in by_index and by_index[i]["cid"] != obj["cid"]:
            raise tv.Invalid(f"two different pulses with index {i}")
        by_index[i] = obj
    return by_index


# ---- runs ----
TS = re.compile(r"^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")


def when(obj):
    ts = content(obj)["payload"]["timestamp"]
    m = TS.match(ts) if isinstance(ts, str) else None
    if not m:
        raise tv.Invalid(f"unexpected timestamp {ts!r}")
    return dt.datetime.fromisoformat(ts[:-1]).replace(tzinfo=dt.timezone.utc)


def day_of(obj):
    return when(obj).strftime("%Y-%m-%d")


def header_bits(obj, request):
    """First 16 bits of the 512-bit output, MSB first. As fetch_curby.py does: leading zero bytes dropped from a
    512-bit output are restored (CURBY_NOTE_v1_A.txt); anything else that is not 64 bytes is an error."""
    out = tv.from_dag_json(content(obj)["payload"]["randomness"])
    n_bits = content(request)["payload"].get("parameters", {}).get("nBitsOut")
    if len(out) < 64 and n_bits == 512:
        out = bytes(64 - len(out)) + out
    if len(out) != 64:
        raise tv.Invalid(f"randomness is {len(out)} bytes with nBitsOut={n_bits}; not covered by "
                         f"CURBY_NOTE_v1_A.txt")
    return out[:2].hex()


def is_randomness(obj):
    return content(obj)["payload"].get("stage") == "randomness"


def build_runs(chain_obj, pulses, verify=True, expected_chain=CHAIN_CID):
    """Verify the whole chain and return [(day, [pulse objects], request pulse)] for every day with a header.
    pulses: a dict {index: pulse}, or a function returning a fresh iterator over the pulses (read twice: once to
    verify everything, keeping only a small summary per pulse, and once to keep the pulses the runs need)."""
    iterate = pulses if callable(pulses) else (lambda: iter(pulses.values()))
    chain_cid, key = tv.check_chain_record(chain_obj, expected_chain)
    info = {}                                   # index -> (cid, links[0] or None, time, stage, round)
    for n, obj in enumerate(iterate(), 1):
        cid, c = tv.check_pulse(obj, chain_cid, key) if verify else (tv.from_dag_json(obj["cid"]), content(obj))
        i = c["index"]
        if not isinstance(i, int) or isinstance(i, bool) or i < 0:
            raise tv.Invalid(f"pulse {cid}: bad index {i!r}")
        if i in info:
            if info[i][0] != cid.raw:
                raise tv.Invalid(f"two different pulses with index {i}")
            continue
        link0 = tv.from_dag_json(c["links"][0]).raw if c["links"] else None
        info[i] = (cid.raw, link0, when(obj), c["payload"].get("stage"), c["payload"].get("round"))
        if n % 10000 == 0:
            print(f"  {n} pulses checked", flush=True)
    if not info:
        raise tv.Invalid("no pulses")
    top = max(info)
    gaps = [i for i in range(top + 1) if i not in info]
    if gaps:
        raise tv.Invalid(f"{len(gaps)} pulse indices missing, first {gaps[:5]}")
    requests = {}
    for i in range(top + 1):
        cid, link0, ts, stage, rnd = info[i]
        if i == 0 and link0 is not None:
            raise tv.Invalid("pulse 0 has links")
        if i > 0 and link0 != info[i - 1][0]:
            raise tv.Invalid(f"pulse {i}: links[0] is not the CID of pulse {i - 1}")
        if i > 0 and ts < info[i - 1][2]:
            raise tv.Invalid(f"pulse {i}: timestamp goes backwards")
        if stage == "request":
            if rnd in requests:
                raise tv.Invalid(f"two request pulses for round {rnd}")
            requests[rnd] = i
    plan, start = [], 0
    for i in range(top + 1):
        day = info[i][2].strftime("%Y-%m-%d")
        if i > 0 and day != info[i - 1][2].strftime("%Y-%m-%d"):
            start = i - 1                       # last pulse dated before this day
        if info[i][3] == "randomness" and not (plan and plan[-1][0] == day):
            if info[i][4] not in requests:
                raise tv.Invalid(f"pulse {i}: no request pulse for its round")
            plan.append((day, range(start, i + 1), requests[info[i][4]]))
    needed = {j for _, r, q in plan for j in (*r, q)}
    keep = {}
    for obj in iterate():
        i = content(obj)["index"]
        if i in needed and i not in keep:
            keep[i] = obj
    return [(day, [keep[j] for j in r], keep[q]) for day, r, q in plan]


def dump_runs(path, chain_obj, runs, made):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"format":' + json.dumps(FORMAT) + ',"made_utc":' + json.dumps(made)
                + ',"source":' + json.dumps(BASE_URL) + ',\n"chain":'
                + json.dumps(chain_obj, separators=(",", ":"), ensure_ascii=False) + ',\n"days":[\n')
        f.write(",\n".join(json.dumps({"day": d, "pulses": ps, "request": rq}, separators=(",", ":"),
                                      ensure_ascii=False) for d, ps, rq in runs))
        f.write("\n]}\n")


def cmd_runs(a):
    with open(os.path.join(a.raw, "chain.json"), encoding="utf-8") as f:
        chain_obj = json.load(f)
    print("verifying every pulse (CID, signature, links); this takes a few minutes", flush=True)
    runs = build_runs(chain_obj, lambda: iter_pulses(a.raw), expected_chain=a.chain)
    made = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dump_runs(a.out, chain_obj, runs, made)
    print(f"{len(runs)} days with a header, {runs[0][0]} to {runs[-1][0]}; "
          f"{sum(len(p) for _, p, _ in runs)} pulses -> {a.out}")
    check_runs_file(a.out, quiet=True, expected_chain=a.chain)
    print("re-read and verified offline: OK")


# ---- verify (offline, CONVENTION_v3 section 5) ----
def check_run(day, pulses, request, chain_cid, key):
    """CONVENTION_v3 section 5: every pulse from the last pulse dated before D (or from index 0, if that is dated
    on D) to the header, consecutive and linked, the header being the first randomness pulse dated on D. Returns
    the header's 16 bits."""
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not pulses:
        raise tv.Invalid(f"{day}: malformed day entry")
    cids = []
    for obj in pulses:
        cid, c = tv.check_pulse(obj, chain_cid, key)
        cids.append(cid)
    if day_of(pulses[0]) == day:
        if content(pulses[0])["index"] != 0:
            raise tv.Invalid(f"{day}: run does not start with the last pulse dated before the day")
        body = pulses
    elif day_of(pulses[0]) < day:
        body = pulses[1:]
    else:
        raise tv.Invalid(f"{day}: first pulse of the run is dated after the day")
    for k in range(1, len(pulses)):
        c = content(pulses[k])
        if c["index"] != content(pulses[k - 1])["index"] + 1:
            raise tv.Invalid(f"{day}: indices not consecutive")
        links = [tv.from_dag_json(x) for x in c["links"]]
        if not links or links[0] != cids[k - 1]:
            raise tv.Invalid(f"{day}: links[0] of index {c['index']} is not the previous pulse")
    if not body or any(day_of(p) != day for p in body):
        raise tv.Invalid(f"{day}: run holds a pulse not dated on the day after its first")
    if not is_randomness(pulses[-1]) or any(is_randomness(p) for p in body[:-1]):
        raise tv.Invalid(f"{day}: last pulse is not the day's first randomness pulse")
    _, rq = tv.check_pulse(request, chain_cid, key)
    head = content(pulses[-1])
    if (rq["payload"].get("stage") != "request" or rq["payload"].get("round") != head["payload"].get("round")
            or rq["index"] >= head["index"]):
        raise tv.Invalid(f"{day}: request pulse is not the header's round's")
    return header_bits(pulses[-1], request)


def check_runs_file(path, quiet=False, expected_chain=CHAIN_CID):
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if doc.get("format") != FORMAT:
        raise tv.Invalid("not a CURBy-Q runs file")
    chain_cid, key = tv.check_chain_record(doc["chain"], expected_chain)
    seen, headers = set(), {}
    for entry in doc["days"]:
        d = entry["day"]
        if d in seen:
            raise tv.Invalid(f"{d}: two runs")
        seen.add(d)
        if set(entry) != {"day", "pulses", "request"}:
            raise tv.Invalid(f"{d}: unexpected fields")
        headers[d] = check_run(d, entry["pulses"], entry["request"], chain_cid, key)
    if not quiet:
        print(f"{path}: chain record and {len(headers)} day runs verified offline")
    return headers


def compare_run2(runs_path, headers, run2_path):
    """Compare with run 2's curbyq.jsonl (fetch_curby.py): same days, same header pulse, same 16 bits."""
    with open(runs_path, encoding="utf-8") as f:
        index = {e["day"]: content(e["pulses"][-1])["index"] for e in json.load(f)["days"]}
    first = {}
    with open(run2_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                d = r["timeStamp"][:10]
                if d not in first or r["timeStamp"] < first[d]["timeStamp"]:
                    first[d] = r
    bad = [d for d in sorted(set(headers) | set(first))
           if d not in headers or d not in first or first[d]["pulseIndex"] != index[d]
           or first[d]["outputValue"][:4] != headers[d]]
    for d in bad[:20]:
        print(f"  differs: {d} copy={headers.get(d)}@{index.get(d)} "
              f"run2={first.get(d, {}).get('outputValue', '')[:4]}@{first.get(d, {}).get('pulseIndex')}")
    print(f"compared with {run2_path}: {len(headers)} days in the copy, {len(first)} in run 2, "
          f"{len(bad)} differ")
    return not bad


def cmd_verify(a):
    headers = check_runs_file(a.file)
    if a.headers:
        for d, h in sorted(headers.items()):
            print(d, h)
    if a.compare and not compare_run2(a.file, headers, a.compare):
        sys.exit("the copy and run 2 disagree: do not use either; report this")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--raw", default="curbyq_raw")
    f.add_argument("--first", type=int, default=0)
    f.add_argument("--last", type=int)
    f.add_argument("--workers", type=int, default=4, help="parallel requests (be polite)")
    f.add_argument("--base-url", default=BASE_URL)
    f.add_argument("--chain", default=CHAIN_CID, help=argparse.SUPPRESS)
    r = sub.add_parser("runs")
    r.add_argument("--raw", default="curbyq_raw")
    r.add_argument("--out", default="curbyq_runs.json")
    r.add_argument("--chain", default=CHAIN_CID, help=argparse.SUPPRESS)
    v = sub.add_parser("verify")
    v.add_argument("file")
    v.add_argument("--headers", action="store_true", help="print each day's 16-bit header")
    v.add_argument("--compare", metavar="CURBYQ_JSONL", help="also compare with run 2's curbyq.jsonl")
    a = ap.parse_args(argv)
    try:
        {"fetch": cmd_fetch, "runs": cmd_runs, "verify": cmd_verify}[a.cmd](a)
    except tv.Invalid as e:
        sys.exit(f"INVALID: {e}")


if __name__ == "__main__":
    main()
