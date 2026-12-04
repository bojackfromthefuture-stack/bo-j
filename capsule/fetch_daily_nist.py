"""
Download the NIST Beacon 2.0 header pulse of every UTC day (CONVENTION_v2.txt, section 2).

  python fetch_daily_nist.py                     # every day from 2018-07-23 to yesterday (UTC); ~3,000 requests
  python fetch_daily_nist.py --first 2024-01-01 --last 2024-12-31
  python fetch_daily_nist.py --batch F1          # a forward batch of SCHEDULE_v2.txt -> nist_F1.jsonl

For each day D it asks the beacon for the pulse at D 00:00:00 UTC (the pulse then, or the next one). If that
pulse is not on day D (an outage), the day is saved as having no header, with the time the beacon returned. No other
request is made: the convention defines the header by this one request. Safe to stop (Ctrl-C) and rerun: days already
saved are skipped, and the day range is fixed on the first run (OUT.range). Then score with header_inbox.py.
"""
import argparse, json, os, sys, time, urllib.error, urllib.request
from datetime import date, datetime, timedelta, timezone


class Failed(Exception):
    pass


def get(url, tries=6):
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=30) as f:
                return json.load(f)["pulse"]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:
            err = e
        time.sleep(min(60, 2 ** k))
    raise Failed(f"{url}: {err}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", help="first UTC day, YYYY-MM-DD (default 2018-07-23, Beacon 2.0's first pulse)")
    ap.add_argument("--last", help="last UTC day, YYYY-MM-DD (default yesterday, UTC)")
    ap.add_argument("--batch", help="forward batch F1, F2, ... (SCHEDULE_v2.txt): sets --first, --last and --out")
    ap.add_argument("--out")
    ap.add_argument("--base-url", default="https://beacon.nist.gov/beacon/2.0")
    ap.add_argument("--delay", type=float, default=0.2, help="seconds between requests (be polite)")
    a = ap.parse_args()
    if a.batch:
        from header_inbox import batch_range
        first, last = (d.isoformat() for d in batch_range(a.batch))
        if (a.first or first) != first or (a.last or last) != last:
            sys.exit(f"{a.batch} is {first} to {last}; leave out --first and --last.")
        if date.fromisoformat(last) >= datetime.now(timezone.utc).date():
            sys.exit(f"{a.batch} ends {last}; download it after that day has ended (UTC).")
        a.first, a.last, a.out = first, last, a.out or f"nist_{a.batch}.jsonl"
    a.out = a.out or "nist_daily.jsonl"

    range_path = a.out + ".range"
    if os.path.exists(range_path):
        with open(range_path) as f:
            saved = json.load(f)
        for k in ("first", "last"):
            if getattr(a, k) is not None and getattr(a, k) != saved[k]:
                sys.exit(f"{a.out} was started with {k} = {saved[k]}. Use a new --out for a different range.")
        a.first, a.last = saved["first"], saved["last"]
    else:
        if os.path.exists(a.out):
            sys.exit(f"{a.out} already exists without a saved range; use a new --out.")
        a.first = a.first or "2018-07-23"
        a.last = a.last or (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
        with open(range_path, "w") as f:
            json.dump({"first": a.first, "last": a.last}, f)

    d0, d1 = date.fromisoformat(a.first), date.fromisoformat(a.last)
    days = [(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]
    have = set()
    if os.path.exists(a.out):
        with open(a.out) as f:
            have = {json.loads(l)["day"] for l in f if l.strip()}
    todo = [d for d in days if d not in have]
    print(f"days {a.first} to {a.last}: {len(have)} already saved, {len(todo)} to fetch -> {a.out}")

    failed, none = [], 0
    t0 = time.time()
    with open(a.out, "a") as f:
        for n, day in enumerate(todo, 1):
            ms = int(datetime.fromisoformat(day + "T00:00:00+00:00").timestamp() * 1000)
            try:
                p = get(f"{a.base_url}/pulse/time/{ms}")
            except Failed as e:
                failed.append(day); print(f"  skipped for now: {e}", flush=True); time.sleep(a.delay); continue
            ts = p.get("timeStamp", "") if p else ""
            if not p or not ts.startswith(day):
                rec = {"day": day, "noHeader": True, "returned": ts or None}
                none += 1
            else:
                if len(bytes.fromhex(p["outputValue"])) != 64:
                    sys.exit(f"{day}: outputValue is not 512 bits; stopped")
                rec = {"day": day, "chainIndex": p["chainIndex"], "pulseIndex": p["pulseIndex"],
                       "timeStamp": ts, "outputValue": p["outputValue"]}
            f.write(json.dumps(rec) + "\n"); f.flush()
            if n % 100 == 0 or n == len(todo):
                rate = n / (time.time() - t0)
                print(f"  {n}/{len(todo)}  ({rate:.1f}/s, ~{(len(todo) - n) / rate / 60:.0f} min left, "
                      f"{none} days without a header)", flush=True)
            time.sleep(a.delay)

    if failed:
        print(f"\n{len(failed)} days could not be fetched. Run the same command again before scoring.")
        sys.exit(1)
    print(f"\nall {len(days):,} days saved.")
    if a.batch:
        print(f"To score forward batch {a.batch} (once, unless the v2-batches workflow does it):")
        print(f"  python header_inbox.py batch {a.batch} {a.out} -")
    else:
        print("This is not a forward batch. Forward batches are scored only with --batch and header_inbox.py batch;")
        print("run 4 (every day to 2 Dec 2026) is already scored and is not scored again.")


if __name__ == "__main__":
    main()
