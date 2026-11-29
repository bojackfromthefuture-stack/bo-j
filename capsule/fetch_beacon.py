"""
Download NIST Randomness Beacon 2.0 pulses to a JSON-lines file for database_inbox.py.

  python fetch_beacon.py --days 1                  # the most recent 1,440 pulses (about 10 minutes)
  python fetch_beacon.py --days 7                  # a week (about 1-2 hours)
  python fetch_beacon.py --first 2000000 --last 2010000

Safe to stop (Ctrl-C) and rerun: pulses already in the file are skipped.
Then test them with the command printed at the end.
"""
import argparse, json, os, sys, time, urllib.error, urllib.request

class Failed(Exception):
    pass

def get(url, tries=6):
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=30) as f:
                return json.load(f)["pulse"]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None                                  # gap in the chain
            err = e
        except Exception as e:                               # timeouts, resets, truncated replies
            err = e
        time.sleep(min(60, 2 ** k))
    raise Failed(f"{url}: {err}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chain", type=int, default=2)
    ap.add_argument("--first", type=int); ap.add_argument("--last", type=int)
    ap.add_argument("--days", type=float, default=1.0, help="used when --first is not given")
    ap.add_argument("--out", default=None)
    ap.add_argument("--base-url", default="https://beacon.nist.gov/beacon/2.0")
    ap.add_argument("--delay", type=float, default=0.2, help="seconds between requests (be polite)")
    a = ap.parse_args()

    if a.last is None:
        last = get(f"{a.base_url}/pulse/last")
        if last["chainIndex"] != a.chain:
            sys.exit(f"current chain is {last['chainIndex']}, not {a.chain}; pass --first/--last explicitly")
        a.last = last["pulseIndex"]
    if a.first is None:
        a.first = max(1, a.last - int(a.days * 1440) + 1)
    out = a.out or f"nist_chain{a.chain}.jsonl"

    have = set()
    if os.path.exists(out):
        with open(out) as f:
            have = {json.loads(l)["pulseIndex"] for l in f if l.strip()}
    todo = [i for i in range(a.first, a.last + 1) if i not in have]
    print(f"chain {a.chain}, pulses {a.first}-{a.last}: {len(have)} already saved, {len(todo)} to fetch -> {out}")

    gaps = 0; failed = []; t0 = time.time()
    with open(out, "a") as f:
        for n, i in enumerate(todo, 1):
            try:
                p = get(f"{a.base_url}/chain/{a.chain}/pulse/{i}")
            except Failed as e:
                failed.append(i); print(f"  skipped for now: {e}", flush=True); time.sleep(a.delay); continue
            if p is None:
                gaps += 1
            else:
                assert p["chainIndex"] == a.chain and p["pulseIndex"] == i and len(p["outputValue"]) == 128
                f.write(json.dumps({"chainIndex": a.chain, "pulseIndex": i, "timeStamp": p["timeStamp"],
                                    "outputValue": p["outputValue"]}) + "\n"); f.flush()
            if n % 100 == 0 or n == len(todo):
                rate = n / (time.time() - t0)
                print(f"  {n}/{len(todo)}  ({rate:.1f}/s, ~{(len(todo) - n) / rate / 60:.0f} min left, {gaps} gaps)", flush=True)
            time.sleep(a.delay)

    if failed:
        print(f"\n{len(failed)} pulses could not be fetched (server problems). Run the same command again to fill them in")
        print("before testing; a test on an incomplete file still works, but the full set is the one that counts.")
        return
    print("\nNow run:")
    print(f'  python database_inbox.py file {out} "NIST-beacon-2.0/chain{a.chain}"')

if __name__ == "__main__":
    main()
