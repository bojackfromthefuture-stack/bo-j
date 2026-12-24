"""
CURBy-Q part of the copies that CONVENTION_v3.txt section 5 requires. Standard library only.

  python copy_curbyq.py fetch                 # download every pulse of the chain, raw, into curbyq_raw/ (resumable)
  python copy_curbyq.py runs                  # verify every pulse and the whole chain, then write each day's
                                              #   first-pulse proof run to curbyq_runs.json
  python copy_curbyq.py verify curbyq_runs.json   # check a runs file offline, as section 5 asks
  python copy_curbyq.py verify curbyq_runs.json --compare curbyq.jsonl   # and against run 2's headers

fetch stores each round exactly as the Twine API serves it, plus the chain record and any pulse that no round
holds, up to the end of the chain given by /curbyq/round/latest (latest.json keeps the highest end seen). It can
be stopped (Ctrl-C) and rerun; it stops by itself after 20 failed rounds in a row, and ends with an error unless
every pulse up to that end is saved. The raw folder is the full chain (about 85,000 pulses); keep it.
The chain as downloaded in December 2026 is also on Zenodo, DOI 10.5281/zenodo.25575842.
runs checks every pulse's CID and RS256 signature against the chain record (twine_verify.py), that indices run 0, 1, 2, ... without a gap, and that each pulse's links[0] is
the CID of the pulse before. For each UTC day D with a "randomness" pulse it then keeps the run from the last
pulse dated before D (or from index 0, if that is dated on D) to the first randomness pulse dated on D, which
proves that pulse is the day's header (CONVENTION_v2.txt section 2), plus that round's request pulse. If that
request lies before the run, the entry's lead holds the pulses linking it to the run.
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
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import twine_verify as tv  # noqa: E402

CHAIN_CID = "bafyriqhijw5soalbtppuwwjbskfiriqy6swa5qd5trgbzx4nypnu7mp7iyhx7m2iin2nxnglmngvjgirzb7bvlisxq3uygoik7ozbybxnftiw"
BASE_URL = "https://api.entwine.me"
FORMAT = "bo-j CURBy-Q day runs v2"            # v2: every day entry has a "lead"


URL_TIMEOUT = 20.0         # seconds, per connection and per read
RETRY_DELAY = 1.0          # seconds; doubled at each try (tests set it lower)
MAX_CONSECUTIVE_FAILED = 20


class Failed(Exception):
    pass


class Stopped(Exception):
    pass


def _retry_after(e):
    v = e.headers.get("Retry-After") if e.headers else None
    try:
        return max(0.0, float(v))
    except (TypeError, ValueError):
        return 0.0                              # absent, or an HTTP date: use the back-off alone


def get_raw(url, tries=6, stop=None):
    """The response body as text, exactly as served; None for 404. Honours Retry-After on 429 and 503. Raises
    Stopped as soon as `stop` (a threading.Event) is set, Failed when every try failed."""
    err = None
    for k in range(tries):
        if stop is not None and stop.is_set():
            raise Stopped()
        delay = RETRY_DELAY * 2 ** k
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                       "User-Agent": "entanglement-time-capsule/1"})
            with urllib.request.urlopen(req, timeout=URL_TIMEOUT) as f:
                return f.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (429, 503):
                delay = max(delay, _retry_after(e))
            err = e
        except Exception as e:
            err = e
        if k + 1 < tries:
            delay = min(delay, 600.0)
            if stop is not None:
                if stop.wait(delay):
                    raise Stopped()
            else:
                time.sleep(delay)
    raise Failed(f"{url}: {err}")


def content(obj):
    return obj["data"]["content"]


def parse_round(body, n):
    """The pulses of round n from a served body; [] for 404 or an empty answer. Failed if it is not a JSON list
    of pulses of round n."""
    if body is None:
        return []
    try:
        pulses = tv.loads(body)
        if not isinstance(pulses, list):
            raise TypeError("not a list")
        for p in pulses:
            c = content(p)
            if not isinstance(c["index"], int) or isinstance(c["index"], bool):
                raise TypeError("index is not an integer")
            if c["payload"].get("round") != n:
                raise Failed(f"round {n}: the answer holds a pulse of round {c['payload'].get('round')!r}")
    except Failed:
        raise
    except (tv.Invalid, KeyError, TypeError, AttributeError) as e:
        raise Failed(f"round {n}: not a list of pulses ({e})") from None
    return pulses


def saved_rounds(path):
    """Rounds already saved with at least one pulse; rounds saved empty (404 or []) are asked for again."""
    done = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = tv.loads(line)
                    if rec["body"] and parse_round(rec["body"], rec["round"]):
                        done.add(rec["round"])
    return done


# ---- fetch ----
def cmd_fetch(a):
    os.makedirs(a.raw, exist_ok=True)
    chain_path = os.path.join(a.raw, "chain.json")
    if not os.path.exists(chain_path):
        body = get_raw(f"{a.base_url}/chains/{a.chain}")
        if body is None:
            sys.exit("the API does not know the CURBy-Q chain record (404); try again later")
        tv.check_chain_record(tv.loads(body), a.chain)
        with open(chain_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(body.rstrip("\n") + "\n")
    rounds_path = os.path.join(a.raw, "rounds.jsonl")
    for path in (rounds_path, os.path.join(a.raw, "pulses.jsonl")):
        drop_partial_line(path)
    try:
        done = saved_rounds(rounds_path)
    except (Failed, tv.Invalid, KeyError, TypeError) as e:
        sys.exit(f"{rounds_path} is damaged ({e}); it was not written by this tool as it stands. Move it aside "
                 f"and run again, or report this")

    # the end of the chain: never lowered by a later, smaller answer (latest.json keeps the highest seen)
    latest_path = os.path.join(a.raw, "latest.json")
    body = get_raw(f"{a.base_url}/curbyq/round/latest")
    latest = parse_latest(body)
    if latest is None:
        sys.exit("the API gave no latest round; try again later")
    if not plausible(latest):
        sys.exit(f"the API's latest answer is implausible (round {latest['round']}, pulse index {latest['top']}: "
                 f"a round holds about 3 pulses); try again later, or report this")
    with open(chain_path, encoding="utf-8") as f:
        chain_cid, key = tv.check_chain_record(tv.load(f), a.chain)
    if not signed_latest(latest, chain_cid, key):
        sys.exit("the API's latest answer does not verify against the chain record; try again later, or report "
                 "this")
    old = None
    if os.path.exists(latest_path):
        with open(latest_path, encoding="utf-8") as f:
            old = tv.load(f)
        if not signed_latest(old, chain_cid, key):
            print(f"{latest_path} does not verify against the chain record; replacing it", flush=True)
        elif old["top"] > latest["top"]:
            print(f"the API's latest round ({latest['round']}) is older than one seen before ({old['round']}); "
                  f"keeping the higher end of chain (delete {latest_path} to reset it, if that end was wrong)",
                  flush=True)
            latest = old
    if latest is not old:
        latest["fetched_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(latest_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(latest, separators=(",", ":")) + "\n")
    last = latest["round"] if a.last is None else a.last
    todo = [n for n in range(a.first, last + 1) if n not in done]
    print(f"chain ends at round {latest['round']}, pulse index {latest['top']}; rounds {a.first}-{last}: "
          f"{len(done)} already saved, {len(todo)} to fetch", flush=True)

    failed, empty, t0 = [], [], time.time()
    stop = threading.Event()
    ex = ThreadPoolExecutor(a.workers)
    pending, queue, consecutive, k = {}, iter(todo), 0, 0
    try:
        with open(rounds_path, "a", encoding="utf-8", newline="\n") as fo:
            while True:
                while len(pending) < 2 * a.workers:          # only a few requests queued at a time
                    n = next(queue, None)
                    if n is None:
                        break
                    pending[ex.submit(get_raw, f"{a.base_url}/curbyq/round/{n}", stop=stop)] = n
                if not pending:
                    break
                finished, _ = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)   # wakes for Ctrl-C
                for fut in finished:
                    n = pending.pop(fut)
                    k += 1
                    try:
                        body = fut.result()
                        pulses = parse_round(body, n)
                    except Failed as e:
                        failed.append(n)
                        print(f"  skipped for now: {e}", flush=True)
                        pulses = None
                    else:
                        if not pulses:
                            empty.append(n)
                    if not pulses:                  # failed or empty: 20 in a row stop the run
                        consecutive += 1
                        if consecutive >= MAX_CONSECUTIVE_FAILED:
                            raise Stopped(f"{consecutive} rounds in a row failed or came back empty: the API seems "
                                          f"down or changed; nothing more was asked. Run the same command later. "
                                          f"If the end of the chain (round {latest['round']}) looks wrong, delete "
                                          f"{latest_path} to reset it.")
                        continue
                    consecutive = 0
                    fo.write(json.dumps({"round": n, "body": body}, separators=(",", ":")) + "\n")
                    fo.flush()
                    if k % 500 == 0:
                        rate = k / (time.time() - t0)
                        print(f"  {k}/{len(todo)}  ({rate:.1f}/s, ~{(len(todo) - k) / rate / 60:.0f} min left)",
                              flush=True)
    except BaseException as e:
        stop.set()
        ex.shutdown(wait=False, cancel_futures=True)
        if not isinstance(e, SystemExit):
            print(f"stopping: waiting for the requests already sent (at most {a.workers}, up to "
                  f"{URL_TIMEOUT:.0f} s)", flush=True)
        if isinstance(e, Stopped):
            sys.exit(f"stopped: {e}")
        if isinstance(e, KeyboardInterrupt):
            sys.exit("stopped by Ctrl-C; what was saved is kept. Run the same command to go on.")
        raise
    finally:
        ex.shutdown(wait=True)
    if empty:
        print(f"{len(empty)} rounds answered empty (404 or []); they will be asked again next time, and their "
              f"pulses are fetched one by one below", flush=True)
    if failed:
        sys.exit(f"{len(failed)} rounds could not be fetched; run the same command again")
    if a.last is not None or a.first != 0:
        print("fetch of the chosen rounds complete (--first or --last given: missing pulses are not filled and "
              "the chain is not checked for completeness)")
        return
    fill_gaps(a, latest["top"])


def count_missing(raw, top):
    have = {content(p)["index"] for p in iter_pulses(raw)}
    return have, top + 1 - sum(1 for i in have if 0 <= i <= top)


def fill_gaps(a, top):
    """Fetch one by one the pulses up to index `top` that no saved round holds."""
    have, n_missing = count_missing(a.raw, top)
    print(f"{len(have)} pulses saved, indices 0-{top} expected; {n_missing} not in any round", flush=True)
    if n_missing:
        consecutive = 0
        try:
            with open(os.path.join(a.raw, "pulses.jsonl"), "a", encoding="utf-8", newline="\n") as fo:
                for i in (i for i in range(top + 1) if i not in have):
                    obj = None
                    try:
                        body = get_raw(f"{a.base_url}/chains/{a.chain}/pulses/{i}")
                        if body is None:
                            raise Failed(f"pulse {i}: not found on the API")
                        obj = tv.loads(body)
                        if content(obj)["index"] != i:
                            raise Failed(f"pulse {i}: the answer is pulse {content(obj)['index']}")
                    except (Failed, tv.Invalid, KeyError, TypeError) as e:
                        consecutive += 1
                        print(f"  {e}", flush=True)
                        if consecutive >= MAX_CONSECUTIVE_FAILED:
                            sys.exit(f"stopped: {consecutive} missing pulses in a row could not be fetched. Run "
                                     f"the same command later. If the end of the chain ({top}) looks wrong, "
                                     f"delete {os.path.join(a.raw, 'latest.json')} to reset it.")
                        continue
                    consecutive = 0
                    fo.write(json.dumps({"index": i, "body": body}, separators=(",", ":")) + "\n")
                    fo.flush()
        except KeyboardInterrupt:
            sys.exit("stopped by Ctrl-C; what was saved is kept. Run the same command to go on.")
        have, n_missing = count_missing(a.raw, top)
    if n_missing:
        first = [i for i in range(top + 1) if i not in have][:5]
        sys.exit(f"{n_missing} pulses up to index {top} are still missing (first {first}); run the same command "
                 f"again later")
    print(f"fetch complete: every pulse 0-{top} saved; next: python copy_curbyq.py runs")


def signed_latest(latest, chain_cid, key):
    """The latest answer's pulses are all CURBy's, on this chain, and give the stated round and top."""
    try:
        pulses = tv.loads(latest["body"])
        for p in pulses:
            tv.check_pulse(p, chain_cid, key)
        return (max(content(p)["payload"]["round"] for p in pulses) == latest["round"]
                and max(content(p)["index"] for p in pulses) == latest["top"])
    except (tv.Invalid, KeyError, TypeError, ValueError, AttributeError):
        return False


def plausible(latest):
    """A round holds a request, a precommit and a randomness (or error) pulse: about 3 pulses a round."""
    return 0 <= latest["round"] and 0 <= latest["top"] <= 4 * (latest["round"] + 1)


def parse_latest(body):
    """{"round": newest round, "top": its highest pulse index, "body": the answer}, or None."""
    if body is None:
        return None
    try:
        pulses = tv.loads(body)
        rnd = max(content(p)["payload"]["round"] for p in pulses)
        top = max(content(p)["index"] for p in pulses)
    except (tv.Invalid, KeyError, TypeError, ValueError, AttributeError):
        return None
    if not isinstance(rnd, int) or not isinstance(top, int):
        return None
    return {"round": rnd, "top": top, "body": body}


def iter_pulses(raw):
    """Every pulse saved in the raw folder, one at a time (a pulse may appear twice)."""
    with open(os.path.join(raw, "rounds.jsonl"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                body = tv.loads(line)["body"]
                yield from (tv.loads(body) if body else [])
    extra = os.path.join(raw, "pulses.jsonl")
    if os.path.exists(extra):
        with open(extra, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield tv.loads(tv.loads(line)["body"])


def drop_partial_line(path):
    """A run stopped mid-write can leave half a line at the end; cut it (that round is fetched again)."""
    if not os.path.exists(path):
        return
    with open(path, "rb+") as f:
        end = f.seek(0, os.SEEK_END)
        pos = end
        while pos > 0:
            step = min(65536, pos)
            f.seek(pos - step)
            chunk = f.read(step)
            if pos == end and chunk.endswith(b"\n"):
                return
            cut = chunk.rfind(b"\n")
            if cut >= 0:
                pos = pos - step + cut + 1
                break
            pos -= step
        if pos < end:
            f.truncate(pos)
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
TS = re.compile(r"(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z", re.ASCII)
DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


def when(obj):
    ts = content(obj)["payload"]["timestamp"]
    m = TS.fullmatch(ts) if isinstance(ts, str) else None
    if not m:
        raise tv.Invalid(f"unexpected timestamp {ts!r}")
    try:
        return dt.datetime.fromisoformat(ts[:-1]).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        raise tv.Invalid(f"unexpected timestamp {ts!r}") from None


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
    """Verify the whole chain and return [(day, [pulse objects], request pulse, [lead pulses])] for every day with
    a header. The lead is empty unless the header's round's request lies before the run; then it is the pulses
    between that request and the run, so that verify can see the request is linked to the run.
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
    plan = [(day, r, q, range(q + 1, r.start) if q < r.start else range(0)) for day, r, q in plan]
    needed = {j for _, r, q, lead in plan for j in (*r, q, *lead)}
    keep = {}
    for obj in iterate():
        i = content(obj)["index"]
        if i in needed and i not in keep:
            if tv.from_dag_json(obj["cid"]).raw != info[i][0]:
                raise tv.Invalid(f"pulse {i} changed between the two passes; the raw folder is being modified")
            keep[i] = obj
    if needed - set(keep):
        raise tv.Invalid("pulses disappeared between the two passes; the raw folder is being modified")
    return [(day, [keep[j] for j in r], keep[q], [keep[j] for j in lead]) for day, r, q, lead in plan]


def dump_runs(path, chain_obj, runs, made):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"format":' + json.dumps(FORMAT) + ',"made_utc":' + json.dumps(made)
                + ',"source":' + json.dumps(BASE_URL) + ',\n"chain":'
                + json.dumps(chain_obj, separators=(",", ":"), ensure_ascii=False) + ',\n"days":[\n')
        f.write(",\n".join(json.dumps({"day": d, "pulses": ps, "request": rq, "lead": ld}, separators=(",", ":"),
                                      ensure_ascii=False) for d, ps, rq, ld in runs))
        f.write("\n]}\n")


def cmd_runs(a):
    with open(os.path.join(a.raw, "chain.json"), encoding="utf-8") as f:
        chain_obj = tv.load(f)
    print("verifying every pulse (CID, signature, links); this takes a few minutes", flush=True)
    runs = build_runs(chain_obj, lambda: iter_pulses(a.raw), expected_chain=a.chain)
    made = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dump_runs(a.out, chain_obj, runs, made)
    print(f"{len(runs)} days with a header, {runs[0][0]} to {runs[-1][0]}; "
          f"{sum(len(p) + len(ld) + (rq not in p) for _, p, rq, ld in runs)} pulses -> {a.out}")
    check_runs_file(a.out, quiet=True, expected_chain=a.chain)
    print("re-read and verified offline: OK")


# ---- verify (offline, CONVENTION_v3 section 5) ----
def check_run(day, pulses, request, lead, chain_cid, key):
    """CONVENTION_v3 section 5: every pulse from the last pulse dated before D (or from index 0, if that is dated
    on D) to the header, consecutive and linked, the header being the first randomness pulse dated on D. Returns
    the header's 16 bits."""
    if not isinstance(day, str) or not DAY.fullmatch(day) or not isinstance(pulses, list) or not pulses:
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
    rq_cid, rq = tv.check_pulse(request, chain_cid, key)
    head = content(pulses[-1])
    if (rq["payload"].get("stage") != "request" or rq["payload"].get("round") != head["payload"].get("round")
            or not isinstance(rq["index"], int) or rq["index"] >= head["index"]):
        raise tv.Invalid(f"{day}: request pulse is not the header's round's")
    first = content(pulses[0])["index"]
    if not isinstance(lead, list):
        raise tv.Invalid(f"{day}: malformed lead")
    if rq["index"] >= first:
        if lead:
            raise tv.Invalid(f"{day}: a lead is given, but the request pulse is in the run")
        if cids[rq["index"] - first] != rq_cid:
            raise tv.Invalid(f"{day}: request pulse is not the run's own pulse at index {rq['index']}")
    else:
        # the request lies before the run: the lead holds every pulse between them, linked, so the request is
        # the one that leads into this run, and no later request of the same round number lies in between
        prev_cid, prev_index = rq_cid, rq["index"]
        for obj in lead + [pulses[0]]:
            cid, c = tv.check_pulse(obj, chain_cid, key)
            links = [tv.from_dag_json(x) for x in c["links"]]
            if c["index"] != prev_index + 1 or not links or links[0] != prev_cid:
                raise tv.Invalid(f"{day}: the lead does not link the request pulse to the run")
            prev_cid, prev_index = cid, c["index"]
    rnd = head["payload"].get("round")
    if any(content(p)["payload"].get("stage") == "request" and content(p)["payload"].get("round") == rnd
           and cid != rq_cid for p, cid in zip(lead + pulses, [None] * len(lead) + cids)):
        raise tv.Invalid(f"{day}: another request pulse of round {rnd} lies between the request and the header")
    return header_bits(pulses[-1], request)


MALFORMED = (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, RecursionError)


def check_runs_file(path, quiet=False, expected_chain=CHAIN_CID):
    with open(path, encoding="utf-8") as f:
        doc = tv.load(f)
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or not isinstance(doc.get("days"), list):
        raise tv.Invalid("not a CURBy-Q runs file")
    chain_cid, key = tv.check_chain_record(doc.get("chain"), expected_chain)
    seen, headers = set(), {}
    for n, entry in enumerate(doc["days"]):
        if not isinstance(entry, dict) or set(entry) != {"day", "pulses", "request", "lead"}:
            raise tv.Invalid(f"day entry {n}: unexpected fields")
        d = entry["day"]
        if d in seen:
            raise tv.Invalid(f"{d}: two runs")
        seen.add(d)
        try:
            headers[d] = check_run(d, entry["pulses"], entry["request"], entry["lead"], chain_cid, key)
        except tv.Invalid:
            raise
        except MALFORMED as e:
            raise tv.Invalid(f"{d}: malformed: {e!r}") from None
    if not quiet:
        print(f"{path}: chain record and {len(headers)} day runs verified offline")
    return headers


# CURBY_NOTE_v1_B.txt: run 2 started at round 1, so its 2023-10-26 header pulse is index 5 (round 1); the
# day's first randomness pulse is index 2 (round 0). That one difference is expected.
KNOWN_DIFFERENCES = {"2023-10-26": {"copy": 2, "run2": 5}}


def compare_run2(runs_path, headers, run2_path):
    """Compare with run 2's curbyq.jsonl (fetch_curby.py): same days, same header pulse, same 16 bits, apart from
    the difference CURBY_NOTE_v1_B.txt records."""
    with open(runs_path, encoding="utf-8") as f:
        index = {e["day"]: content(e["pulses"][-1])["index"] for e in tv.load(f)["days"]}
    first = {}
    with open(run2_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = tv.loads(line)
                d = r["timeStamp"][:10]
                if d not in first or r["timeStamp"] < first[d]["timeStamp"]:
                    first[d] = r
    differ = [d for d in sorted(set(headers) | set(first))
              if d not in headers or d not in first or first[d]["pulseIndex"] != index[d]
              or first[d]["outputValue"][:4] != headers[d]]
    known = [d for d in differ if d in KNOWN_DIFFERENCES and d in headers and d in first
             and index[d] == KNOWN_DIFFERENCES[d]["copy"] and first[d]["pulseIndex"] == KNOWN_DIFFERENCES[d]["run2"]]
    for d in known:
        print(f"  expected (CURBY_NOTE_v1_B.txt): {d} copy={headers[d]}@{index[d]} "
              f"run2={first[d]['outputValue'][:4]}@{first[d]['pulseIndex']}")
    bad = [d for d in differ if d not in known]
    for d in bad[:20]:
        print(f"  differs: {d} copy={headers.get(d)}@{index.get(d)} "
              f"run2={first.get(d, {}).get('outputValue', '')[:4]}@{first.get(d, {}).get('pulseIndex')}")
    print(f"compared with {run2_path}: {len(headers)} days in the copy, {len(first)} in run 2, "
          f"{len(bad)} differ" + (f" (and {len(known)} expected difference)" if known else ""))
    return not bad


def cmd_verify(a):
    headers = check_runs_file(a.file, expected_chain=a.chain)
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
    f.add_argument("--first", type=int, default=0, help="first round (a partial fetch if not 0)")
    f.add_argument("--last", type=int, help="last round (a partial fetch: gaps are not filled or checked)")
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
    v.add_argument("--chain", default=CHAIN_CID, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        {"fetch": cmd_fetch, "runs": cmd_runs, "verify": cmd_verify}[a.cmd](a)
    except tv.Invalid as e:
        sys.exit(f"INVALID: {e}")
    except MALFORMED as e:
        if a.cmd == "fetch":
            raise
        sys.exit(f"INVALID: malformed input: {e!r}")


if __name__ == "__main__":
    main()
