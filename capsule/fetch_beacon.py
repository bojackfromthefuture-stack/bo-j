"""
Download NIST Randomness Beacon 2.0 pulses to a JSON-lines file for database_inbox.py.

  python fetch_beacon.py --days 1                  # the most recent 1,440 pulses (about 30 minutes)
  python fetch_beacon.py --days 7                  # a week (about 3-4 hours)
  python fetch_beacon.py --first 2000000 --last 2010000

Safe to stop (Ctrl-C) and rerun: pulses already in the file are skipped. The range is saved next to the
output file (OUT.range) on the first run, so a rerun keeps the same range instead of growing to newer pulses.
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
    ap.add_argument("--chain", type=int, help="beacon chain (default 2)")
    ap.add_argument("--first", type=int); ap.add_argument("--last", type=int)
    ap.add_argument("--days", type=float, default=1.0, help="used when --first is not given")
    ap.add_argument("--out", default=None)
    ap.add_argument("--base-url", default="https://beacon.nist.gov/beacon/2.0")
    ap.add_argument("--delay", type=float, default=0.2, help="seconds between requests (be polite)")
    a = ap.parse_args()

    out = a.out or f"nist_chain{a.chain or 2}.jsonl"
    range_path = out + ".range"
    if os.path.exists(range_path):                       # resuming: keep the range fixed on the first run
        with open(range_path) as f:
            saved = json.load(f)
        for k in ("chain", "first", "last"):
            given = getattr(a, k)
            if given is not None and given != saved[k]:
                sys.exit(f"{out} was started with {k} = {saved[k]}, not {given}. Use a new --out for a different range.")
        a.chain, a.first, a.last = saved["chain"], saved["first"], saved["last"]
    elif os.path.exists(out) and (a.first is None or a.last is None):
        sys.exit(f"{out} already has pulses but no saved range. Give both --first and --last explicitly (from the\n"
                 f"first output line of the first run, 'pulses FIRST-LAST'), so the batch keeps its original range.")
    else:
        a.chain = a.chain or 2
        if a.last is None:
            last = get(f"{a.base_url}/pulse/last")
            if last is None or last["chainIndex"] != a.chain:
                sys.exit("could not read the newest pulse on this chain; pass --first/--last explicitly")
            a.last = last["pulseIndex"]
        if a.first is None:
            a.first = max(1, a.last - int(a.days * 1440) + 1)
        with open(range_path, "w") as f:
            json.dump({"chain": a.chain, "first": a.first, "last": a.last}, f)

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
                if p.get("chainIndex") != a.chain or p.get("pulseIndex") != i:
                    sys.exit(f"asked for chain {a.chain} pulse {i}, got {p.get('chainIndex')}/{p.get('pulseIndex')}; stopped")
                if len(bytes.fromhex(p["outputValue"])) != 64:
                    sys.exit(f"pulse {i}: outputValue is not 512 bits; stopped")
                f.write(json.dumps({"chainIndex": a.chain, "pulseIndex": i, "timeStamp": p["timeStamp"],
                                    "outputValue": p["outputValue"]}) + "\n"); f.flush()
            if n % 100 == 0 or n == len(todo):
                rate = n / (time.time() - t0)
                print(f"  {n}/{len(todo)}  ({rate:.1f}/s, ~{(len(todo) - n) / rate / 60:.0f} min left, {gaps} gaps)", flush=True)
            time.sleep(a.delay)

    if failed:
        print(f"\n{len(failed)} pulses could not be fetched (server problems). Run the same command again to fill them in")
        print("before testing; a test on an incomplete file still works, but the full set is the one that counts.")
        sys.exit(1)
    print("\nNow run:")
    print(f'  python database_inbox.py file {out} "NIST-beacon-2.0/chain{a.chain}"')

if __name__ == "__main__":
    main()
