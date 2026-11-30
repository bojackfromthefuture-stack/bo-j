"""
Download CURBy-Q (Bell-test) randomness rounds to a JSON-lines file for database_inbox.py.
How the convention applies to CURBy is fixed in CURBY_NOTE_v1.txt.

  python fetch_curby.py                       # every round, 1 to the latest (about 28,300)
  python fetch_curby.py --first 1 --last 500  # a range of round numbers

Safe to stop (Ctrl-C) and rerun: rounds already saved are skipped. Then test with:
  python database_inbox.py file curbyq.jsonl CURBy-Q
"""
import argparse, base64, json, os, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

CURBYQ_CID = "bafyriqhijw5soalbtppuwwjbskfiriqy6swa5qd5trgbzx4nypnu7mp7iyhx7m2iin2nxnglmngvjgirzb7bvlisxq3uygoik7ozbybxnftiw"

class Failed(Exception):
    pass

def get(url, tries=6):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                       "User-Agent": "entanglement-time-capsule/1"})
            with urllib.request.urlopen(req, timeout=30) as f:
                return json.load(f)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            err = e
        except Exception as e:
            err = e
        time.sleep(min(60, 2 ** k))
    raise Failed(f"{url}: {err}")

def content(pulse):
    return pulse.get("data", {}).get("content") or pulse.get("content") or {}

def to_bytes(v):
    """payload.randomness: DAG-JSON bytes {"/": {"bytes": base64}}, or hex / list fallbacks."""
    if isinstance(v, dict) and isinstance(v.get("/"), dict) and "bytes" in v["/"]:
        s = v["/"]["bytes"]
        return base64.b64decode(s + "=" * (-len(s) % 4))
    if isinstance(v, str) and len(v) == 128:
        return bytes.fromhex(v)
    if isinstance(v, list):
        return bytes(v)
    raise ValueError(f"unrecognised randomness encoding: {type(v).__name__}")

def parse_round(n, pulses):
    """-> ("ok", record) | ("error", None) | ("missing", None) | ("incomplete", None)"""
    if not pulses:
        return "missing", None
    for p in pulses:
        c = content(p)
        pl = c.get("payload", {})
        if pl.get("round") != n:
            raise ValueError(f"round {n}: a pulse belongs to round {pl.get('round')}")
        chain = c.get("chain", {}).get("/") if isinstance(c.get("chain"), dict) else c.get("chain")
        if chain != CURBYQ_CID:
            raise ValueError(f"round {n}: pulse not on the CURBy-Q chain ({chain})")
        if pl.get("stage") == "error":
            return "error", None
        if pl.get("stage") == "randomness":
            out = to_bytes(pl["randomness"])
            if len(out) != 64:
                raise ValueError(f"round {n}: randomness is {len(out)} bytes, expected 64")
            return "ok", {"source": "CURBy-Q", "round": n, "pulseIndex": int(c["index"]),
                          "timeStamp": pl.get("timestamp"), "outputValue": out.hex()}
    return "incomplete", None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--last", type=int)
    ap.add_argument("--out", default="curbyq.jsonl")
    ap.add_argument("--workers", type=int, default=4, help="parallel requests (be polite)")
    ap.add_argument("--base-url", default="https://api.entwine.me")
    a = ap.parse_args()

    if a.last is None:
        latest = get(f"{a.base_url}/curbyq/round/latest")
        a.last = max(content(p).get("payload", {}).get("round", 0) for p in latest)
        print(f"latest complete round: {a.last}")
    done_path = a.out + ".done"                      # rounds already settled (ok, error or missing)
    done = set()
    if os.path.exists(done_path):
        with open(done_path) as f:
            done = {int(l.split()[0]) for l in f if l.strip()}
    todo = [n for n in range(a.first, a.last + 1) if n not in done]
    print(f"rounds {a.first}-{a.last}: {len(done)} already settled, {len(todo)} to fetch -> {a.out}")

    counts = {"ok": 0, "error": 0, "missing": 0, "incomplete": 0}; failed = []
    lock = threading.Lock(); t0 = time.time()
    with open(a.out, "a") as fo, open(done_path, "a") as fd, ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(get, f"{a.base_url}/curbyq/round/{n}"): n for n in todo}
        for k, fut in enumerate(as_completed(futs), 1):
            n = futs[fut]
            try:
                status, rec = parse_round(n, fut.result())
            except Failed as e:
                failed.append(n); print(f"  skipped for now: {e}", flush=True); continue
            with lock:
                counts[status] += 1
                if rec:
                    fo.write(json.dumps(rec) + "\n"); fo.flush()
                if status != "incomplete":           # incomplete rounds are retried on the next run
                    fd.write(f"{n} {status}\n"); fd.flush()
            if k % 200 == 0 or k == len(todo):
                rate = k / (time.time() - t0)
                print(f"  {k}/{len(todo)}  ({rate:.1f}/s, ~{(len(todo) - k) / rate / 60:.0f} min left)  {counts}", flush=True)

    with open(a.out) as f:
        idx = [json.loads(l)["pulseIndex"] for l in f if l.strip()]
    if len(set(idx)) != len(idx):
        sys.exit("duplicate pulse indices in the output file: do not analyse it; report this")
    if failed:
        print(f"\n{len(failed)} rounds could not be fetched. Run the same command again before testing.")
        return
    print(f"\nsaved {len(idx)} randomness pulses ({len(idx) * 512:,} bits). Now run:")
    print(f"  python database_inbox.py file {a.out} CURBy-Q")

if __name__ == "__main__":
    main()
