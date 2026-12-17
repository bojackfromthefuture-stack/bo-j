"""
NIST part of the copies that CONVENTION_v3.txt section 5 requires. Standard library only.

  python copy_nist.py fetch                    # each day's header pulse and the pulse before it, plus every
                                               #   certificate they name, into nist_raw/ (resumable)
  python copy_nist.py days                     # verify everything, write nist_days.json and nist_certs.txt
  python copy_nist.py verify nist_days.json    # check a days file offline, as section 5 asks
  python copy_nist.py verify nist_days.json --compare nist_daily.jsonl    # and against run 4's headers

For each UTC day D from 2018-07-23 to yesterday, fetch asks the beacon for the pulse at D 00:00:00 UTC (the pulse
then, or the next one; CONVENTION_v2.txt section 2). A 404 is retried on a later run: for a past day the beacon
always has a later pulse. If the answer is dated on D, it then fetches the pulse its "previous"
value names. If that pulse is also dated on D, the first answer was not the day's first pulse, and fetch walks back
until it reaches the last pulse dated before D (at most 30 steps). A day whose 00:00 answer is dated after D has no
header. Each certificate named by a saved pulse is fetched once; its SHA-512 over its DER encoding must equal the
certificateId. One request at a time, 0.2 s apart; it can be stopped (Ctrl-C) and rerun, and stops by itself after
20 failed requests in a row.

days verifies every saved pulse (signature against its certificate, outputValue) and writes, for each day with a
header, the header pulse and the pulse whose outputValue is its "previous" value, dated before D (none for pulse 1
of chain 1, the first pulse of Beacon 2.0). It also writes nist_certs.txt, the certificate list for CERTS.txt. Each
day saved without a header must be proven empty: the next day with a header has a "before" pulse dated before it.
days reports every problem it finds and writes nothing if there is one; --skip-day leaves a day out, and the days
file records it. verify needs the certificate list (copies/CERTS.txt by default) unless --no-certs is given.
The signing format is NIST's deployed one, which differs from the 2019 draft NISTIR 8213: see NIST_NOTE_v1.txt.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nist_verify as nv  # noqa: E402

BASE_URL = "https://beacon.nist.gov/beacon/2.0"
FIRST_DAY = dt.date(2018, 7, 23)
GENESIS = (1, 1, "2018-07-23T19:26:00.000Z")         # chain 1, pulse 1: the first pulse of Beacon 2.0
FORMAT = "bo-j NIST day proofs v1"
URL_TIMEOUT = 20.0
RETRY_DELAY = 1.0
MAX_CONSECUTIVE_FAILED = 20
MAX_WALK_BACK = 30
PREV_URI = re.compile(r"https://beacon\.nist\.gov/beacon/2\.0/chain/([1-9][0-9]{0,5})/pulse/([1-9][0-9]{0,9})",
                      re.ASCII)
TS = re.compile(r"(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}\.\d{3}Z", re.ASCII)
DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


class Failed(Exception):
    pass


def _retry_after(e):
    try:
        return max(0.0, float(e.headers.get("Retry-After")))
    except (TypeError, ValueError, AttributeError):
        return 0.0


def get_raw(url, tries=6):
    """The body as text; None for 404. Honours Retry-After on 429 and 503; Failed when every try failed."""
    err = None
    for k in range(tries):
        delay = RETRY_DELAY * 2 ** k
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "entanglement-time-capsule/1"})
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
            time.sleep(min(delay, 600.0))
    raise Failed(f"{url}: {err}")


def when(p):
    ts = p.get("timeStamp") if isinstance(p, dict) else None
    m = TS.fullmatch(ts) if isinstance(ts, str) else None
    if not m:
        raise nv.Invalid(f"unexpected timeStamp {ts!r}")
    try:
        dt.date.fromisoformat(m.group(1))
    except ValueError:
        raise nv.Invalid(f"unexpected timeStamp {ts!r}") from None
    return ts


def day_of(p):
    return when(p)[:10]


def previous_of(p):
    """(chain, pulse, value) named by the pulse's "previous" list value."""
    lv = p["listValues"][0]
    if lv.get("type") != "previous":
        raise nv.Invalid("first list value is not 'previous'")
    m = PREV_URI.fullmatch(lv["uri"]) if isinstance(lv.get("uri"), str) else None
    return (int(m.group(1)), int(m.group(2)), lv["value"].lower()) if m else (None, None, lv["value"].lower())


def is_genesis(p):
    return (p.get("chainIndex"), p.get("pulseIndex"), p.get("timeStamp")) == GENESIS


def parse_pulse(body, what):
    if body is None:
        return None
    try:
        doc = nv.loads(body)
        p = doc["pulse"]
        nv.signed_bytes(p)                    # shape check; signatures are checked by `days`
        when(p)
        return p
    except (nv.Invalid, KeyError, TypeError, AttributeError) as e:
        raise Failed(f"{what}: not a Beacon 2.0 pulse ({e})") from None


def day_ms(day):
    return int(dt.datetime.combine(day, dt.time(0), dt.timezone.utc).timestamp() * 1000)


# ---- fetch ----
class Session:
    def __init__(self, base_url, delay):
        self.base_url, self.delay, self.consecutive = base_url, delay, 0

    def get(self, path):
        time.sleep(self.delay)
        try:
            body = get_raw(self.base_url + path)
        except Failed:
            self.fail()
            raise
        self.consecutive = 0
        return body

    def fail(self):
        self.consecutive += 1
        if self.consecutive >= MAX_CONSECUTIVE_FAILED:
            sys.exit(f"stopped: {self.consecutive} requests in a row failed; the beacon seems down. What was saved "
                     f"is kept; run the same command later.")

    def pulse(self, path, what):
        body = self.get(path)                       # a failed request is counted by get()
        try:
            return parse_pulse(body, what)
        except Failed:
            self.fail()                             # a bad answer counts as a failure too
            raise


def fetch_day(s, day):
    """{"day", "header", "before"} for a day with a header, {"day", "noHeader", "returned"} otherwise."""
    d = day.isoformat()
    h = s.pulse(f"/pulse/time/{day_ms(day)}", f"{d} 00:00")
    if h is None:                               # a later pulse always exists for a past day: retry later
        s.fail()
        raise Failed(f"{d}: the beacon answered 404 for 00:00")
    if day_of(h) > d:
        return {"day": d, "noHeader": True, "returned": h["timeStamp"]}
    if day_of(h) < d:
        raise Failed(f"{d}: the 00:00 answer is dated {h['timeStamp']}, before the day")
    for _ in range(MAX_WALK_BACK):
        if is_genesis(h):
            return {"day": d, "header": h, "before": None}
        c, i, value = previous_of(h)
        if c is None:                           # an unusual URI: the pulse before in the same chain, if it fits
            if h["pulseIndex"] <= 1:
                raise Failed(f"{d}: pulse {h['chainIndex']}/{h['pulseIndex']} names no previous pulse")
            c, i = h["chainIndex"], h["pulseIndex"] - 1
        b = s.pulse(f"/chain/{c}/pulse/{i}", f"{d} previous {c}/{i}")
        if b is None or b["outputValue"].lower() != value:
            raise Failed(f"{d}: pulse {c}/{i} is not the one pulse {h['chainIndex']}/{h['pulseIndex']} names")
        if day_of(b) < d:
            return {"day": d, "header": h, "before": b}
        if day_of(b) > d:
            raise Failed(f"{d}: previous pulse {c}/{i} is dated after the day")
        h = b                                   # the 00:00 answer was not the day's first pulse: walk back
    raise Failed(f"{d}: more than {MAX_WALK_BACK} pulses on the day before the 00:00 answer")


def saved(path, key):
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if line.strip():
                    try:
                        rec = nv.loads(line)
                        out[rec[key]] = rec
                    except (nv.Invalid, KeyError, TypeError) as e:
                        sys.exit(f"{path} line {n} is damaged ({e}); move the file aside and run again, or report "
                                 f"this")
    return out


def drop_partial_line(path):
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


def cmd_fetch(a):
    os.makedirs(a.raw, exist_ok=True)
    days_path, certs_path = os.path.join(a.raw, "days.jsonl"), os.path.join(a.raw, "certs.jsonl")
    for path in (days_path, certs_path):
        drop_partial_line(path)
    first = dt.date.fromisoformat(a.first) if a.first else FIRST_DAY
    last = dt.date.fromisoformat(a.last) if a.last else dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(1)
    if last >= dt.datetime.now(dt.timezone.utc).date():
        sys.exit(f"{last} has not ended yet (UTC); choose an earlier --last")
    have = saved(days_path, "day")
    todo = [first + dt.timedelta(n) for n in range((last - first).days + 1)]
    todo = [d for d in todo if d.isoformat() not in have]
    print(f"days {first} to {last}: {len(have)} already saved, {len(todo)} to fetch "
          f"(about {len(todo) * 2 * (a.delay + 0.3) / 60:.0f} min)", flush=True)
    s, failed, t0 = Session(a.base_url, a.delay), [], time.time()
    try:
        with open(days_path, "a", encoding="utf-8", newline="\n") as fo:
            for k, day in enumerate(todo, 1):
                try:
                    rec = fetch_day(s, day)
                except Failed as e:
                    failed.append(day)
                    print(f"  skipped for now: {e}", flush=True)
                    continue
                fo.write(json.dumps(rec, separators=(",", ":")) + "\n")
                fo.flush()
                if k % 100 == 0:
                    rate = k / (time.time() - t0)
                    print(f"  {k}/{len(todo)}  ({rate:.1f} days/s, ~{(len(todo) - k) / rate / 60:.0f} min left)",
                          flush=True)
        need = set()
        for rec in saved(days_path, "day").values():
            for p in (rec.get("header"), rec.get("before")):
                if p:
                    need.add(p["certificateId"].lower())
        got = saved(certs_path, "certificateId")
        with open(certs_path, "a", encoding="utf-8", newline="\n") as fo:
            for cid in sorted(need - set(got)):
                try:
                    pem = s.get(f"/certificate/{cid}")
                    if pem is None:
                        raise Failed(f"certificate {cid[:16]}...: not found")
                    if nv.load_certificate(pem)[0] != cid:
                        raise Failed(f"certificate {cid[:16]}...: its SHA-512 is not its certificateId")
                except (Failed, nv.Invalid) as e:
                    failed.append(cid)
                    print(f"  skipped for now: {e}", flush=True)
                    continue
                fo.write(json.dumps({"certificateId": cid, "pem": pem}, separators=(",", ":")) + "\n")
                fo.flush()
                print(f"  certificate {cid[:16]}... saved", flush=True)
    except KeyboardInterrupt:
        sys.exit("stopped by Ctrl-C; what was saved is kept. Run the same command to go on.")
    if failed:
        sys.exit(f"{len(failed)} days or certificates could not be fetched; run the same command again")
    print("fetch complete; next: python copy_nist.py days")


# ---- days ----
def check_day(entry, keys):
    """CONVENTION_v3 section 5: the header pulse dated on D, and the pulse whose outputValue is its "previous"
    value dated before D, or the header is pulse 1 of chain 1. Returns the header's 16 bits."""
    if not isinstance(entry, dict) or set(entry) != {"day", "header", "before"}:
        raise nv.Invalid("day entry: unexpected fields")
    d = entry["day"]
    if not isinstance(d, str) or not DAY.fullmatch(d):
        raise nv.Invalid(f"{d!r}: malformed day")
    h = nv.check_pulse(entry["header"], keys)
    if day_of(h) != d:
        raise nv.Invalid(f"{d}: the header pulse is dated {h['timeStamp']}")
    b = entry["before"]
    if b is None:
        if not is_genesis(h):
            raise nv.Invalid(f"{d}: no pulse before the header, and the header is not pulse 1 of chain 1")
    else:
        nv.check_pulse(b, keys)
        if b["outputValue"].lower() != h["listValues"][0]["value"].lower():
            raise nv.Invalid(f"{d}: the pulse before is not the one the header's 'previous' value names")
        if not day_of(b) < d:
            raise nv.Invalid(f"{d}: the pulse before the header is not dated before the day")
    out = bytes.fromhex(h["outputValue"])
    if len(out) != 64:
        raise nv.Invalid(f"{d}: outputValue is not 512 bits")
    return out[:2].hex()


def keys_from(certs, listed=None):
    """{certificateId: (n, e)}; each id must be the SHA-512 of its certificate's DER, and in `listed` if given."""
    keys = {}
    if not isinstance(certs, dict):
        raise nv.Invalid("certificates malformed")
    for cid, pem in certs.items():
        got, key = nv.load_certificate(pem) if isinstance(pem, str) else (None, None)
        if got != cid:
            raise nv.Invalid(f"certificate {str(cid)[:16]}...: its SHA-512 is not its certificateId")
        if listed is not None and cid not in listed:
            raise nv.Invalid(f"certificate {cid[:16]}... is not listed in CERTS.txt")
        keys[cid] = key
    return keys


CERT_LINE = re.compile(r"([0-9A-Fa-f]{128})(?:[ \t]+.*)?", re.ASCII)


def read_certs_list(path):
    """The certificate ids in a CERTS.txt file: each line is an id (128 hex digits, either case), optionally
    followed by spaces and free text; blank lines and lines starting with # are ignored; any other line is an
    error, so that a mistyped id is never silently dropped."""
    ids = set()
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = CERT_LINE.fullmatch(line)
            if not m:
                raise nv.Invalid(f"{path} line {n} is not an id followed by optional text")
            ids.add(m.group(1).lower())
    return ids


def prove_no_header_days(days, entries):
    """Each day saved without a header must be proven empty: the next day with a header has a "before" pulse (the
    last pulse before its header, signed by NIST) dated before that day. Returns (problems, unproven days)."""
    problems, unproven, i = [], [], 0
    by_day = {e["day"]: e for e in entries}
    header_days = sorted(by_day)
    for d in sorted(x for x, r in days.items() if r.get("noHeader")):
        while i < len(header_days) and header_days[i] <= d:
            i += 1
        if i == len(header_days):
            unproven.append(d)
            continue
        b = by_day[header_days[i]]["before"]
        if b is None or day_of(b) >= d:
            problems.append(f"{d}: saved as having no header, but the beacon has pulse "
                            f"{b and (b['chainIndex'], b['pulseIndex'])} dated {b and b['timeStamp']}; delete the "
                            f"day's line from days.jsonl and fetch again")
    return problems, unproven


def cmd_days(a):
    days = saved(os.path.join(a.raw, "days.jsonl"), "day")
    certs = {cid: r["pem"] for cid, r in saved(os.path.join(a.raw, "certs.jsonl"), "certificateId").items()}
    if not days:
        sys.exit("no days saved; run fetch first")
    keys = keys_from(certs)
    skip = dict(x.split("=", 1) if "=" in x else (x, "") for x in (a.skip_day or []))
    problems, entries, used, none = [], [], set(), 0
    first, last = min(days), max(days)
    span = (dt.date.fromisoformat(last) - dt.date.fromisoformat(first)).days + 1
    missing = [d for d in (dt.date.fromisoformat(first) + dt.timedelta(n) for n in range(span))
               if d.isoformat() not in days]
    if missing:
        problems.append(f"{len(missing)} days between {first} and {last} were never fetched (first {missing[0]}); "
                        f"run fetch again")
    for d in sorted(days):
        rec = days[d]
        if rec.get("noHeader"):
            none += 1
            continue
        if d in skip:
            continue
        entry = {"day": d, "header": rec["header"], "before": rec["before"]}
        try:
            check_day(entry, keys)
        except nv.Invalid as e:
            problems.append(str(e))
            continue
        for p in (rec["header"], rec["before"]):
            if p:
                used.add(p["certificateId"].lower())
        entries.append(entry)
    prev = None
    for e in entries:                      # the same pulse cannot head two days; headers are in time order
        key = (e["header"]["chainIndex"], e["header"]["pulseIndex"])
        if prev is not None and not key > prev:
            problems.append(f"{e['day']}: header pulse {key} does not come after the previous day's {prev}")
        prev = key
    more, unproven = prove_no_header_days(days, entries)
    problems += more
    unknown = sorted(set(skip) - {d for d, r in days.items() if not r.get("noHeader")})
    if unknown:
        problems.append(f"--skip-day names days that have no saved header: {', '.join(unknown)}")
    if problems:
        for p in problems[:50]:
            print(f"  {p}")
        sys.exit(f"INVALID: {len(problems)} problems (listed above); nothing was written")
    if not entries:
        sys.exit("no day with a header; nothing was written")
    if unproven:
        print(f"note: {len(unproven)} days after {entries[-1]['day']} have no header yet and cannot be proven empty "
              f"until a later day has one: {', '.join(unproven[:5])}{' ...' if len(unproven) > 5 else ''}")
    made = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    head = {"format": FORMAT, "made_utc": made, "source": BASE_URL,
            "skipped_days": [{"day": d, "reason": skip[d]} for d in sorted(skip)],
            "certificates": {cid: certs[cid] for cid in sorted(used)}}
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(head, separators=(",", ":"))[:-1] + ',\n"days":[\n'
                + ",\n".join(json.dumps(e, separators=(",", ":")) for e in entries) + "\n]}\n")
    with open(a.certs_out, "w", encoding="utf-8", newline="\n") as f:
        f.write("# NIST Beacon 2.0 signing certificates: SHA-512 of each certificate's DER encoding (its certificateId),\n"
                "# then free text. Lines starting with # are comments.\n")
        for cid in sorted(used):
            f.write(f"{cid}  fetched from {BASE_URL}/certificate/<id> on {made[:10]}\n")
    print(f"{len(entries)} days with a header and {none} without (each proven empty"
          f"{'' if not unproven else ', but the last ' + str(len(unproven))}), {entries[0]['day']} to "
          f"{entries[-1]['day']}; {len(skip)} skipped; {len(used)} certificates -> {a.out}, {a.certs_out}")
    check_days_file(a.out, read_certs_list(a.certs_out), quiet=True)
    print(f"re-read and verified offline against {a.certs_out}: OK")


# ---- verify ----
MALFORMED = (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, RecursionError)


def check_days_file(path, certs_list=None, quiet=False):
    with open(path, encoding="utf-8") as f:
        doc = nv.loads(f.read())
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or not isinstance(doc.get("days"), list):
        raise nv.Invalid("not a NIST days file")
    keys = keys_from(doc.get("certificates"), certs_list)
    headers = {}
    for n, entry in enumerate(doc["days"]):
        try:
            d = entry["day"] if isinstance(entry, dict) else None
            if d in headers:
                raise nv.Invalid(f"{d}: two entries")
            headers[d] = check_day(entry, keys)
        except nv.Invalid:
            raise
        except MALFORMED as e:
            raise nv.Invalid(f"day entry {n}: malformed: {e!r}") from None
    if not quiet:
        print(f"{path}: {len(keys)} certificates and {len(headers)} days verified offline")
    return headers


def compare_run4(days_path, headers, run4_path):
    """Compare with run 4's nist_daily.jsonl (fetch_daily_nist.py): same days with a header, same pulse."""
    with open(days_path, encoding="utf-8") as f:
        mine = {e["day"]: e["header"] for e in nv.loads(f.read())["days"]}
    theirs = {}
    with open(run4_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = nv.loads(line)
                if not r.get("noHeader"):
                    theirs[r["day"]] = r
    span = (min(theirs), max(theirs)) if theirs else (None, None)
    bad = []
    for d in sorted(set(mine) | set(theirs)):
        if span[0] and not span[0] <= d <= span[1]:
            continue                            # outside run 4's range
        m, t = mine.get(d), theirs.get(d)
        if m is None or t is None or (m["chainIndex"], m["pulseIndex"]) != (t["chainIndex"], t["pulseIndex"]) \
                or m["outputValue"].lower() != t["outputValue"].lower():
            bad.append(d)
    for d in bad[:20]:
        m, t = mine.get(d), theirs.get(d)
        print(f"  differs: {d} copy={m and (m['chainIndex'], m['pulseIndex'])} "
              f"run4={t and (t['chainIndex'], t['pulseIndex'])}")
    inside = sum(1 for d in mine if span[0] and span[0] <= d <= span[1])
    print(f"compared with {run4_path} ({span[0]} to {span[1]}): {inside} days in the copy, {len(theirs)} in run 4, "
          f"{len(bad)} differ")
    return not bad


DEFAULT_CERTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "copies", "CERTS.txt")


def cmd_verify(a):
    if a.no_certs:
        listed = None
        print("certificates NOT checked against CERTS.txt: this is a self-check, not the v3 check")
    else:
        path = a.certs or DEFAULT_CERTS
        if not os.path.exists(path):
            sys.exit(f"no certificate list at {path}: give --certs CERTS.txt (v3 trusts only certificates listed "
                     f"there), or --no-certs for a self-check")
        listed = read_certs_list(path)
        print(f"certificates checked against {path} ({len(listed)} listed)")
    headers = check_days_file(a.file, listed)
    if a.headers:
        for d, h in sorted(headers.items()):
            print(d, h)
    if a.compare and not compare_run4(a.file, headers, a.compare):
        sys.exit("the copy and run 4 disagree: do not use either; report this")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--raw", default="nist_raw")
    f.add_argument("--first", help="first UTC day, YYYY-MM-DD (default 2018-07-23)")
    f.add_argument("--last", help="last UTC day, YYYY-MM-DD (default yesterday, UTC)")
    f.add_argument("--delay", type=float, default=0.2, help="seconds between requests (be polite)")
    f.add_argument("--base-url", default=BASE_URL)
    d = sub.add_parser("days")
    d.add_argument("--raw", default="nist_raw")
    d.add_argument("--out", default="nist_days.json")
    d.add_argument("--certs-out", default="nist_certs.txt")
    d.add_argument("--skip-day", action="append", metavar="DAY[=REASON]", help="leave a day out (repeatable); "
                   "recorded in the days file")
    v = sub.add_parser("verify")
    v.add_argument("file")
    v.add_argument("--certs", metavar="CERTS_TXT", help="the certificate list (default: copies/CERTS.txt next to "
                   "this tool); every certificate must be listed there")
    v.add_argument("--no-certs", action="store_true", help="self-check only: do not check certificates against a "
                   "list (not the v3 check)")
    v.add_argument("--headers", action="store_true", help="print each day's 16-bit header")
    v.add_argument("--compare", metavar="NIST_DAILY_JSONL", help="also compare with run 4's nist_daily.jsonl")
    a = ap.parse_args(argv)
    try:
        {"fetch": cmd_fetch, "days": cmd_days, "verify": cmd_verify}[a.cmd](a)
    except nv.Invalid as e:
        sys.exit(f"INVALID: {e}")
    except MALFORMED as e:
        if a.cmd == "fetch":
            raise
        sys.exit(f"INVALID: malformed input: {e!r}")


if __name__ == "__main__":
    main()
