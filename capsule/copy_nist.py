"""
NIST part of the copies that CONVENTION_v3.txt section 5 requires. Standard library only.

  python copy_nist.py fetch                    # each day's header pulse and the pulse before it, plus every
                                               #   certificate they name, into nist_raw/ (resumable)
  python copy_nist.py days                     # verify everything, write nist_days.json and nist_certs.txt
  python copy_nist.py verify nist_days.json    # check a days file offline, as section 5 asks
  python copy_nist.py verify nist_days.json --compare nist_daily.jsonl    # and against run 4's headers

For each UTC day D from 2018-07-23 (today included, once its first pulse is out), fetch asks the beacon for the
pulse at D 00:00:00 UTC (CONVENTION_v2.txt section 2), then walks back through the pulses each signed "previous"
value names until it reaches one dated before D (at most 30 steps). If the pulse just after that one is dated on D,
it is the day's header; if it is dated after D, the day has no pulse, and both pulses are kept as the proof. A 404 is
retried on a later run. Each certificate the pulses name is fetched once; its SHA-512 over its DER encoding must
equal the certificateId. One request at a time, 0.2 s apart; it can be stopped (Ctrl-C) and rerun, and stops by
itself after 20 failed requests in a row.

days verifies every saved pulse and proof and writes nist_days.json: first_day and last_day; for each day with a
header, the header pulse and the pulse before it (none for pulse 1 of chain 1, the first pulse of Beacon 2.0); the
pair proving the empty days at the end ("end"); the pairs proving any empty day that the next held day cannot prove
because a skipped day lies between ("empty"); and the skipped days with their reasons. It lists every problem it
finds and then writes nothing if there is one. It also writes nist_certs.txt, the certificate list for CERTS.txt.

verify checks every pulse against a certificate listed in CERTS.txt (copies/CERTS.txt by default) and proves the
copy complete: each day from first_day to last_day is held, proven empty, or skipped. The signing format is NIST's
deployed one, which differs from the 2019 draft NISTIR 8213: see NIST_NOTE_v1.txt.
"""
import argparse
import datetime as dt
import hashlib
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
FORMAT = "bo-j NIST day proofs v3"            # v3: corrections; v2: first_day, last_day, end, empty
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
        self.base_url, self.delay, self.consecutive, self.cache = base_url, delay, 0, {}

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

    def pulse(self, path, what, cache=False):
        if cache and path in self.cache:
            return self.cache[path]
        body = self.get(path)                       # a failed request is counted by get()
        try:
            p = parse_pulse(body, what)
        except Failed:
            self.fail()                             # a bad answer counts as a failure too
            raise
        if cache and p is not None:
            self.cache[path] = p
        return p


class NotFound(Failed):
    pass


class Unlinked(Failed):
    """A pulse that is not pulse 1 of chain 1 but names no previous pulse (all-zero value, no URI): NIST restarted
    without linking back, so nothing can show what came before it."""


ZERO = "00" * 64


def find_previous(s, p, what):
    """The pulse p's signed "previous" value names, fetched and checked by its outputValue."""
    c, i, value = previous_of(p)
    if value == ZERO and p["listValues"][0].get("uri") is None:
        raise Unlinked(f"{what}: pulse {p['chainIndex']}/{p['pulseIndex']} names no previous pulse (an unlinked "
                       f"restart)")
    if c is None:                               # an unusual URI: the pulse before in the same chain, if it fits
        if p["pulseIndex"] <= 1:
            raise Failed(f"{what}: pulse {p['chainIndex']}/{p['pulseIndex']} names no previous pulse")
        c, i = p["chainIndex"], p["pulseIndex"] - 1
    b = s.pulse(f"/chain/{c}/pulse/{i}", f"{what} previous {c}/{i}", cache=True)
    if b is None or b["outputValue"].lower() != value:
        raise Failed(f"{what}: pulse {c}/{i} is not the one pulse {p['chainIndex']}/{p['pulseIndex']} names")
    return b


def fetch_day(s, day, today):
    """One day, each claim proven by pulses NIST signed:
    {"day", "header", "before"}: the header is dated on the day and "before", the pulse its "previous" names, is
        dated before it (None only for pulse 1 of chain 1);
    {"day", "noHeader": True, "after", "before"}: "after" is dated after the day and "before", the pulse its
        "previous" names, is dated before it, so the day has no pulse;
    the same with "before": None and "unlinked": True when the walk back reaches a pulse that names no previous
        pulse (an unlinked restart): the day cannot be proven, and `days` refuses it unless it is skipped;
    None: the day is today and its first pulse is not out yet."""
    d = day.isoformat()
    cur = s.pulse(f"/pulse/time/{day_ms(day)}", f"{d} 00:00")
    if cur is None:
        if day == today:
            return None
        s.fail()                                # a later pulse always exists for a past day: retry later
        raise NotFound(f"{d}: the beacon answered 404 for 00:00")
    if day_of(cur) < d:
        if day == today:                        # the beacon answered with its latest pulse: not out yet
            return None
        raise Failed(f"{d}: the 00:00 answer is dated {cur['timeStamp']}, before the day")
    for _ in range(MAX_WALK_BACK):              # walk back to the first pulse dated on or after the day
        if is_genesis(cur):
            if day_of(cur) != d:
                raise Failed(f"{d}: the day is before the beacon's first pulse")
            return {"day": d, "header": cur, "before": None}
        try:
            b = find_previous(s, cur, d)
        except Unlinked:
            if day_of(cur) == d:
                return {"day": d, "header": cur, "before": None, "unlinked": True}
            return {"day": d, "noHeader": True, "after": cur, "before": None, "unlinked": True}
        if day_of(b) < d:
            if day_of(cur) == d:
                return {"day": d, "header": cur, "before": b}
            return {"day": d, "noHeader": True, "after": cur, "before": b}
        cur = b
    raise Failed(f"{d}: more than {MAX_WALK_BACK} pulses between the 00:00 answer and the day's first pulse")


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


def pulses_of(rec):
    return [p for p in (rec.get("header"), rec.get("after"), rec.get("before")) if p]


def cmd_fetch(a):
    os.makedirs(a.raw, exist_ok=True)
    days_path, certs_path = os.path.join(a.raw, "days.jsonl"), os.path.join(a.raw, "certs.jsonl")
    source_path = os.path.join(a.raw, "source.txt")
    if os.path.exists(source_path):
        with open(source_path, encoding="utf-8") as f:
            source = f.read().strip()
        if source != a.base_url:
            sys.exit(f"{a.raw} was fetched from {source}; use a new --raw folder for {a.base_url}")
    else:
        with open(source_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(a.base_url + "\n")
    for path in (days_path, certs_path):
        drop_partial_line(path)
    today = dt.datetime.now(dt.timezone.utc).date()
    first = dt.date.fromisoformat(a.first) if a.first else FIRST_DAY
    last = dt.date.fromisoformat(a.last) if a.last else today      # today is saved once its first pulse is out
    if first < FIRST_DAY:
        sys.exit(f"Beacon 2.0 begins on {FIRST_DAY}; choose a later --first")
    if last > today:
        sys.exit(f"{last} has not begun yet (UTC); choose an earlier --last")
    have = saved(days_path, "day")
    todo = [first + dt.timedelta(n) for n in range((last - first).days + 1)]
    todo = [d for d in todo if d.isoformat() not in have]
    print(f"days {first} to {last}: {len(have)} already saved, {len(todo)} to fetch "
          f"(about {len(todo) * 2 * (a.delay + 0.3) / 60:.0f} min)", flush=True)
    s, failed, not_found, t0 = Session(a.base_url, a.delay), [], [], time.time()
    try:
        with open(days_path, "a", encoding="utf-8", newline="\n") as fo:
            for k, day in enumerate(todo, 1):
                try:
                    rec = fetch_day(s, day, today)
                except Failed as e:
                    failed.append(day)
                    if isinstance(e, NotFound):
                        not_found.append(day)
                    print(f"  skipped for now: {e}", flush=True)
                    continue
                if rec is None:
                    print(f"  {day}: today's first pulse is not out yet; nothing saved for it", flush=True)
                    continue
                fo.write(json.dumps(rec, separators=(",", ":")) + "\n")
                fo.flush()
                if k % 100 == 0:
                    rate = k / (time.time() - t0)
                    print(f"  {k}/{len(todo)}  ({rate:.1f} days/s, ~{(len(todo) - k) / rate / 60:.0f} min left)",
                          flush=True)
        need = {p["certificateId"].lower() for rec in saved(days_path, "day").values() for p in pulses_of(rec)}
        got = saved(certs_path, "certificateId")
        with open(certs_path, "a", encoding="utf-8", newline="\n") as fo:
            for cid in sorted(need - set(got)):
                url = f"{a.base_url}/certificate/{cid}"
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
                stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                fo.write(json.dumps({"certificateId": cid, "url": url, "fetched_utc": stamp, "pem": pem},
                                    separators=(",", ":")) + "\n")
                fo.flush()
                print(f"  certificate {cid[:16]}... saved", flush=True)
    except KeyboardInterrupt:
        sys.exit("stopped by Ctrl-C; what was saved is kept. Run the same command to go on.")
    if failed:
        tail = todo[-len(not_found):] if not_found else []
        if not_found and not_found == tail and len(not_found) == len(failed):
            sys.exit(f"the beacon answered 404 for the last {len(not_found)} days of the range ({not_found[0]} on): "
                     f"it may have published nothing since. If so, choose an earlier --last; otherwise run the same "
                     f"command again later")
        sys.exit(f"{len(failed)} days or certificates could not be fetched; run the same command again")
    print("fetch complete; next: python copy_nist.py days")


# ---- checks shared by days and verify ----
SIGNATURE_ERRORS = ("bad signature", "no certificate held")


def check_pulse(p, keys):
    """Verify one pulse as CONVENTION_v3 section 5 (iii) says: its signature verifies against a certificate the copy
    holds (any of `keys`, the certificate the pulse names first), and its outputValue is SHA-512 of the signed fields
    followed by the signature. Each try is nist_verify.check_pulse, unchanged, given that one certificate's key under
    the name the pulse uses. Returns the id of the certificate whose key verifies."""
    named = p.get("certificateId") if isinstance(p, dict) else None
    named = named.lower() if isinstance(named, str) else ""
    for cid in ([named] if named in keys else []) + sorted(k for k in keys if k != named):
        try:
            nv.check_pulse(p, {named: keys[cid]})
            return cid
        except nv.Invalid as e:
            if not str(e).endswith(SIGNATURE_ERRORS):
                raise                               # malformed, or outputValue wrong: the same under any key
    raise nv.Invalid(f"pulse {p.get('chainIndex')}/{p.get('pulseIndex')}: its signature verifies against no "
                     f"certificate the copy holds")


def check_day(entry, keys):
    """CONVENTION_v3 section 5: the header pulse dated on D, and the pulse whose outputValue is its "previous"
    value dated before D, or the header is pulse 1 of chain 1. Returns the header's 16 bits."""
    if not isinstance(entry, dict) or set(entry) != {"day", "header", "before"}:
        raise nv.Invalid("day entry: unexpected fields")
    d = entry["day"]
    if not isinstance(d, str) or not DAY.fullmatch(d):
        raise nv.Invalid(f"{d!r}: malformed day")
    check_pulse(entry["header"], keys)
    h = entry["header"]
    if day_of(h) != d:
        raise nv.Invalid(f"{d}: the header pulse is dated {h['timeStamp']}")
    b = entry["before"]
    if b is None:
        if not is_genesis(h):
            raise nv.Invalid(f"{d}: no pulse before the header, and the header is not pulse 1 of chain 1 (pulse "
                             f"{h['chainIndex']}/{h['pulseIndex']} names no previous pulse, or the record is "
                             f"incomplete)")
    else:
        check_link(b, h, keys, d)
        if not day_of(b) < d:
            raise nv.Invalid(f"{d}: the pulse before the header is not dated before the day")
    out = bytes.fromhex(h["outputValue"])
    if len(out) != 64:
        raise nv.Invalid(f"{d}: outputValue is not 512 bits")
    return out[:2].hex()


def check_link(b, p, keys, what):
    """b and p verify, and b is the pulse p's signed "previous" value names."""
    check_pulse(p, keys)
    check_pulse(b, keys)
    if b["outputValue"].lower() != p["listValues"][0]["value"].lower():
        raise nv.Invalid(f"{what}: the pulse before is not the one the 'previous' value names")


def check_empty(rec, keys):
    """A day without a pulse: "after" is dated after it, "before" (the pulse "after" names as previous) before it."""
    d = rec["day"]
    if rec.get("before") is None:
        a = rec.get("after") or {}
        raise nv.Invalid(f"{d}: cannot be proven empty: pulse {a.get('chainIndex')}/{a.get('pulseIndex')}, the first "
                         f"after it, names no previous pulse (an unlinked restart)")
    check_link(rec["before"], rec["after"], keys, d)
    if not (day_of(rec["before"]) < d < day_of(rec["after"])):
        raise nv.Invalid(f"{d}: saved as having no header, but the pulses {rec['before']['timeStamp']} and "
                         f"{rec['after']['timeStamp']} do not span the day; delete its line from days.jsonl and fetch "
                         f"again")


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
    followed by spaces and free text, which never removes the id; blank lines and lines starting with # are
    ignored; any other line is an error, so that a mistyped id is never silently dropped."""
    ids = set()
    with open(path, encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = CERT_LINE.fullmatch(line)
            if not m:
                raise nv.Invalid(f"{path} line {n} is not an id followed by optional text")
            ids.add(m.group(1).lower())
    return ids


SKIP_LINE = re.compile(r"(\d{4}-\d{2}-\d{2})[ \t]+(\S.*)", re.ASCII)


def read_skip_file(path):
    """Days to leave out of the copy, one per line: the day (YYYY-MM-DD), spaces, then the reason, which is
    required. Blank lines and lines starting with # are ignored; any other line, or a day given twice, is an
    error."""
    out = {}
    with open(path, encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = SKIP_LINE.fullmatch(line)
            if not m:
                raise nv.Invalid(f"{path} line {n} is not a day followed by a reason")
            try:
                dt.date.fromisoformat(m.group(1))
            except ValueError:
                raise nv.Invalid(f"{path} line {n}: {m.group(1)} is not a date") from None
            if m.group(1) in out:
                raise nv.Invalid(f"{path} line {n}: {m.group(1)} is given twice")
            out[m.group(1)] = m.group(2).strip()
    return out


CORRECTION_LINE = re.compile(r"([1-9][0-9]{0,5}) ([1-9][0-9]{0,9}) (previous|hour|day|month|year) ([0-9A-Fa-f]{128}) "
                             r"([0-9A-Fa-f]{128})", re.ASCII)
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SKIPS = os.path.join(HERE, "NIST_SKIPS_v1.txt")
DEFAULT_CORRECTIONS = os.path.join(HERE, "NIST_CORRECTIONS_v1.txt")
PINNED_LISTS = {                                       # the SHA-256 NIST_NOTE_v1_A.txt section 4 gives
    "NIST_SKIPS_v1.txt": "6525115a122002a856f7865eba47bbcf2772ac9474a4a8e6810580428946c41b",
    "NIST_CORRECTIONS_v1.txt": "9103c8f12986957093c66f20dd38848a8d440197a3b0e4eea1a26ad5e103ce89"}


def list_fingerprint(path, pinned_name):
    """A line naming the list's SHA-256, flagged when it is not the one NIST_NOTE_v1_A.txt pins."""
    with open(path, "rb") as f:
        h = hashlib.sha256(f.read()).hexdigest()
    pinned = PINNED_LISTS[pinned_name]
    return (f"  {path}: SHA-256 {h}" + ("" if h == pinned else
            f"\n  WARNING: this is not the {pinned_name} that NIST_NOTE_v1_A.txt pins ({pinned[:16]}...)"))


def read_corrections(path):
    """Pulses to hold as NIST signed them: {(chain, pulse): (field, served value, signed value)}, values in lower
    case. One per line: chain, pulse, list value type, served value, signed value; # comments; anything else is an
    error."""
    out = {}
    with open(path, encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = CORRECTION_LINE.fullmatch(line)
            if not m:
                raise nv.Invalid(f"{path} line {n} is not: chain pulse field served-value signed-value")
            key = (int(m.group(1)), int(m.group(2)))
            if key in out:
                raise nv.Invalid(f"{path} line {n}: pulse {key} is given twice")
            if m.group(4).lower() == m.group(5).lower():
                raise nv.Invalid(f"{path} line {n}: the served and signed values are the same")
            out[key] = (m.group(3), m.group(4).lower(), m.group(5).lower())
    return out


def apply_corrections(rec, corrections, applied, problems):
    """Replace, in each pulse of a raw record, a listed served value by the value NIST signed."""
    for role in ("header", "before", "after"):
        p = rec.get(role)
        key = (p.get("chainIndex"), p.get("pulseIndex")) if isinstance(p, dict) else None
        if key not in corrections:
            continue
        field, served, signed = corrections[key]
        lv = [x for x in p["listValues"] if x.get("type") == field]
        have = lv[0]["value"].lower() if len(lv) == 1 else None
        if have == signed:                      # NIST serves the signed value: nothing to restore, but the copy
            applied[key] = {"chainIndex": key[0], "pulseIndex": key[1], "field": field, "served": served}
            continue                            # still lists it, as verify requires of every pinned pulse held
        if have != served:
            problems.append(f"{rec['day']}: pulse {key[0]}/{key[1]} serves {field} {str(have)[:16]}..., not the "
                            f"value the correction list gives")
            continue
        lv[0]["value"] = signed.upper()
        applied[key] = {"chainIndex": key[0], "pulseIndex": key[1], "field": field, "served": served}


def date_range(first, last):
    a, b = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    return [(a + dt.timedelta(n)).isoformat() for n in range((b - a).days + 1)]


def prev_day(d):
    return (dt.date.fromisoformat(d) - dt.timedelta(1)).isoformat()


# ---- days ----
def cmd_days(a):
    days = saved(os.path.join(a.raw, "days.jsonl"), "day")
    cert_recs = saved(os.path.join(a.raw, "certs.jsonl"), "certificateId")
    certs = {cid: r["pem"] for cid, r in cert_recs.items()}
    if not days:
        sys.exit("no days saved; run fetch first")
    source = BASE_URL
    if os.path.exists(os.path.join(a.raw, "source.txt")):
        with open(os.path.join(a.raw, "source.txt"), encoding="utf-8") as f:
            source = f.read().strip()
    keys = keys_from(certs)
    problems, entries, used, empty = [], [], set(), []
    skip, corrections, applied = {}, {}, {}
    skip_file = a.skip_file or (DEFAULT_SKIPS if os.path.exists(DEFAULT_SKIPS) else None)
    corr_file = a.corrections or (DEFAULT_CORRECTIONS if os.path.exists(DEFAULT_CORRECTIONS) else None)
    try:
        if skip_file:
            skip.update(read_skip_file(skip_file))
        if corr_file:
            corrections = read_corrections(corr_file)
    except nv.Invalid as e:
        sys.exit(f"INVALID: {e}")
    skip = {d: why for d, why in skip.items() if d in days}      # a listed day outside the fetched range
    for x in a.skip_day or []:
        d, _, why = x.partition("=")
        if d in skip:
            sys.exit(f"INVALID: {d} is skipped twice")
        skip[d] = why
    first, last = min(days), max(days)
    if first < FIRST_DAY.isoformat():
        problems.append(f"days before {FIRST_DAY} are saved; Beacon 2.0 begins then. Fetch into a new --raw folder")
    missing = [d for d in date_range(first, last) if d not in days]
    if missing:
        problems.append(f"{len(missing)} days between {first} and {last} were never fetched (first {missing[0]}); "
                        f"run fetch again")
    for d in sorted(days):
        rec = days[d]
        if d in skip:
            continue
        apply_corrections(rec, corrections, applied, problems)
        try:
            if rec.get("noHeader"):
                check_empty(rec, keys)
                empty.append(d)
                continue
            entry = {"day": d, "header": rec["header"], "before": rec["before"]}
            check_day(entry, keys)
        except nv.Invalid as e:
            problems.append(str(e))
            continue
        except MALFORMED as e:
            problems.append(f"{d}: malformed record ({e!r}); delete its line from days.jsonl and fetch again")
            continue
        entries.append(entry)
    prev = None
    for e in entries:                      # the same pulse cannot head two days; headers are in time order
        key = (e["header"]["chainIndex"], e["header"]["pulseIndex"])
        if prev is not None and not key > prev:
            problems.append(f"{e['day']}: header pulse {key} does not come after the previous day's {prev}")
        prev = key
    unknown = sorted({x.partition("=")[0] for x in a.skip_day or []} - set(days))
    if unknown:
        problems.append(f"the skips name days that were never fetched: {', '.join(unknown)}")
    if last in skip:
        problems.append(f"the last day ({last}) cannot be skipped; fetch with an earlier --last into a new folder")
    if problems:
        for p in problems[:50]:
            print(f"  {p}")
        sys.exit(f"INVALID: {len(problems)} problems (listed above); nothing was written")
    if not entries:
        sys.exit("no day with a header; nothing was written")
    end = None
    if entries[-1]["day"] < last:          # the empty days at the end, proven by the last day's pair
        end = {"after": days[last]["after"], "before": days[last]["before"]}
    unprovable = set()                     # empty days the next held day cannot prove (a skipped day between)
    prev = prev_day(first)
    try:
        for e in entries:
            if e["before"] is not None:
                gap(prev, prev_day(e["day"]), day_of(e["before"]), skip, unprovable)
            prev = e["day"]
        if end:
            gap(prev, last, day_of(end["before"]), skip, unprovable)
    except nv.Invalid as e:
        sys.exit(f"INVALID: {e}; nothing was written")
    own = [{"day": d, "after": days[d]["after"], "before": days[d]["before"]} for d in sorted(unprovable)]
    written = set()
    for e in entries + ([end] if end else []) + own:       # the certificates whose keys verify the pulses written
        for p in (e.get("header"), e.get("before"), e.get("after")):
            if p:
                used.add(check_pulse(p, keys))
                written.add((p["chainIndex"], p["pulseIndex"]))
    made = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    head = {"format": FORMAT, "made_utc": made, "source": source, "first_day": first, "last_day": last,
            "skipped_days": [{"day": d, "reason": skip[d]} for d in sorted(skip)],
            "corrections": [applied[k] for k in sorted(applied) if k in written],
            "certificates": {cid: certs[cid] for cid in sorted(used)}, "end": end, "empty": own}
    out_tmp, certs_tmp = a.out + ".unchecked", a.certs_out + ".unchecked"
    with open(out_tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(head, separators=(",", ":"))[:-1] + ',\n"days":[\n'
                + ",\n".join(json.dumps(e, separators=(",", ":")) for e in entries) + "\n]}\n")
    with open(certs_tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("# NIST Beacon 2.0 signing certificates: SHA-512 of each certificate's DER encoding (its certificateId),\n"
                "# then free text, which never removes the id. Lines starting with # are comments.\n")
        for cid in sorted(used):
            r = cert_recs[cid]
            f.write(f"{cid}  served at {r.get('url', source + '/certificate/' + cid)}, fetched "
                    f"{r.get('fetched_utc', made)}\n")
    try:                                        # the files take their names only once they check
        check_days_file(out_tmp, read_certs_list(certs_tmp), quiet=True, partial_ok=True,
                        skips_list=read_skip_file(skip_file) if skip_file and not a.skip_day else None,
                        corrections_list=corrections if corr_file else None)
    except BaseException:
        for t in (out_tmp, certs_tmp):
            try:
                os.remove(t)
            except OSError:
                pass
        print("the files written did not pass the re-read check: nothing was written", file=sys.stderr)
        raise
    os.replace(certs_tmp, a.certs_out)
    os.replace(out_tmp, a.out)
    print(f"{first} to {last}: {len(entries)} days with a header, {len(empty)} proven empty, {len(skip)} skipped, "
          f"{len(head['corrections'])} pulses held as NIST signed them; {len(used)} certificates -> {a.out}, "
          f"{a.certs_out}")
    if first != FIRST_DAY.isoformat():
        print(f"note: this is a partial copy (it starts on {first}, not {FIRST_DAY}); verify refuses it without "
              f"--partial")
    print(f"re-read and verified offline against {a.certs_out}: OK")


# ---- verify ----
MALFORMED = (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, RecursionError)
DOC_KEYS = {"format", "made_utc", "source", "first_day", "last_day", "skipped_days", "corrections", "certificates",
            "end", "empty", "days"}


def check_days_file(path, certs_list=None, quiet=False, partial_ok=False, skips_list=None, corrections_list=None):
    """Every pulse verifies (CONVENTION_v3 section 5), and the copy is complete: from first_day to last_day each day
    is held with its header, proven empty by the next held day's "before" pulse (or by "end" after the last one),
    or listed in skipped_days. Returns {day: 16-bit header}."""
    with open(path, encoding="utf-8") as f:
        doc = nv.loads(f.read())
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or set(doc) != DOC_KEYS \
            or not isinstance(doc["days"], list):
        raise nv.Invalid(f"not a NIST days file ({FORMAT})")
    try:
        return _check_days_doc(doc, certs_list, quiet, partial_ok, path, skips_list, corrections_list)
    except nv.Invalid:
        raise
    except MALFORMED as e:
        raise nv.Invalid(f"malformed days file: {e!r}") from None


def _check_days_doc(doc, certs_list, quiet, partial_ok, path, skips_list=None, corrections_list=None):
    keys = keys_from(doc["certificates"], certs_list)
    first, last = doc["first_day"], doc["last_day"]
    if not (isinstance(first, str) and DAY.fullmatch(first) and isinstance(last, str) and DAY.fullmatch(last)
            and FIRST_DAY.isoformat() <= first <= last):
        raise nv.Invalid("first_day / last_day malformed")
    if first != FIRST_DAY.isoformat() and not partial_ok:
        raise nv.Invalid(f"partial copy: it starts on {first}, not {FIRST_DAY} (v3 section 7 asks for every day from "
                         f"the archive's first); use --partial to check it anyway")
    skipped = {}
    for s in doc["skipped_days"]:
        if not isinstance(s, dict) or set(s) != {"day", "reason"} or not isinstance(s["reason"], str):
            raise nv.Invalid("skipped_days malformed")
        if not (isinstance(s["day"], str) and DAY.fullmatch(s["day"]) and first <= s["day"] < last) \
                or s["day"] in skipped:
            raise nv.Invalid(f"skipped day {s['day']!r} is outside the copy, the last day, or repeated")
        skipped[s["day"]] = s["reason"]
    proven = {}                             # empty days proven by their own pair (where a skip hides them)
    if not isinstance(doc["empty"], list):
        raise nv.Invalid("'empty' malformed")
    for rec in doc["empty"]:
        if not isinstance(rec, dict) or set(rec) != {"day", "after", "before"}:
            raise nv.Invalid("'empty' entry malformed")
        d = rec["day"]
        if not (isinstance(d, str) and DAY.fullmatch(d) and first <= d <= last) or d in proven or d in skipped:
            raise nv.Invalid(f"'empty' day {d!r} is outside the copy, repeated or skipped")
        check_empty(rec, keys)
        proven[d] = rec
    headers, unprovable = {}, set()
    prev = prev_day(first)                  # every day after `prev` up to the next held day must be accounted for
    for n, entry in enumerate(doc["days"]):
        d = entry["day"] if isinstance(entry, dict) else None
        if not isinstance(d, str) or not first <= d <= last or d <= prev or d in skipped or d in proven:
            raise nv.Invalid(f"day entry {n} ({d!r}) is outside the copy, out of order, repeated or skipped")
        headers[d] = check_day(entry, keys)
        b = entry["before"]
        if b is None:                       # genesis: nothing before it to account for
            if d != FIRST_DAY.isoformat() or prev != prev_day(first):
                raise nv.Invalid(f"{d}: genesis out of place")
        else:
            gap(prev, prev_day(d), day_of(b), skipped, unprovable)
        prev = d
    if prev < last:
        e = doc["end"]
        if not isinstance(e, dict) or set(e) != {"after", "before"}:
            raise nv.Invalid(f"days after {prev} up to {last} have no proof that they are empty ('end' is missing)")
        check_link(e["before"], e["after"], keys, "end")
        if not day_of(e["after"]) > last:
            raise nv.Invalid(f"'end': its 'after' pulse is not dated after {last}")
        gap(prev, last, day_of(e["before"]), skipped, unprovable)
    elif doc["end"] is not None:
        raise nv.Invalid("'end' given, but the last day is held")
    if not headers:
        raise nv.Invalid("no day with a header")
    hidden = sorted(unprovable - set(proven))
    if hidden:
        raise nv.Invalid(f"{len(hidden)} days before a skipped day are neither held nor proven empty (the copy is "
                         f"incomplete): {', '.join(hidden[:10])}")
    if skips_list is not None:              # the skips must be exactly the pinned list's, within the copy's range
        want = {d: why for d, why in skips_list.items() if first <= d <= last}
        if want != skipped:
            diff = sorted(set(want.items()) ^ set(skipped.items()))
            raise nv.Invalid(f"the skipped days are not the pinned skip list's (first difference: {diff[0][0]})")
    held = {}
    for e in doc["days"] + ([doc["end"]] if doc["end"] else []) + doc["empty"]:
        for p in (e.get("header"), e.get("before"), e.get("after")):
            if p:
                held[(p["chainIndex"], p["pulseIndex"])] = p
    if not isinstance(doc["corrections"], list):
        raise nv.Invalid("'corrections' malformed")
    recorded = set()
    for c in doc["corrections"]:
        if not isinstance(c, dict) or set(c) != {"chainIndex", "pulseIndex", "field", "served"}:
            raise nv.Invalid("'corrections' entry malformed")
        key = (c["chainIndex"], c["pulseIndex"])
        if key in recorded:
            raise nv.Invalid(f"correction of pulse {key} is recorded twice")
        recorded.add(key)
        p = held.get(key)
        lv = [x for x in p["listValues"] if x.get("type") == c["field"]] if p else []
        if not lv or lv[0]["value"].lower() == str(c["served"]).lower():
            raise nv.Invalid(f"correction of pulse {key}: the pulse is not held, or holds the served value")
        if corrections_list is not None and (corrections_list.get(key) is None or corrections_list[key][:2] !=
                                             (c["field"], str(c["served"]).lower())
                                             or corrections_list[key][2] != lv[0]["value"].lower()):
            raise nv.Invalid(f"correction of pulse {key} is not the pinned correction list's")
    if corrections_list is not None:        # every held pulse that holds a pinned signed value must say so
        for key, (field, served, signed) in corrections_list.items():
            p = held.get(key)
            lv = [x for x in p["listValues"] if x.get("type") == field] if p else []
            if lv and lv[0]["value"].lower() == signed and key not in recorded:
                raise nv.Invalid(f"pulse {key} is held with its {field} value restored, but the copy does not "
                                 f"record the correction")
    empty = len(date_range(first, last)) - len(headers) - len(skipped)
    made = doc["made_utc"]
    if not quiet:
        print(f"{path}: {len(keys)} certificates; {first} to {last}: {len(headers)} days with a header, {empty} "
              f"proven empty, {len(skipped)} skipped")
        for d, why in sorted(skipped.items()):
            print(f"  skipped {d}: {why or '(no reason given)'}")
        if doc["corrections"]:
            c = doc["corrections"]
            print(f"  {len(c)} pulses held as NIST signed them, their {c[0]['field']} value restored "
                  f"(pulses {c[0]['chainIndex']}/{c[0]['pulseIndex']} to {c[-1]['chainIndex']}/{c[-1]['pulseIndex']})")
        if isinstance(made, str) and DAY.match(made[:10]) and last < made[:10]:
            print(f"  WARNING: the copy says it was made on {made[:10]} but ends on {last}; v3 section 7 asks a copy "
                  f"to hold every day to its date (check last_day against the copy's timestamp)")
    return headers


def gap(prev, stop, latest, skipped, unprovable):
    """Days in (prev, stop] are claimed to hold no pulse, except skipped days. `latest` is the date of the pulse just
    before the next held header (or before end's "after" pulse), so no day after `latest` up to `stop` has a pulse.
    If `latest` is after `prev`, that day had a pulse and must be skipped; the days between `prev` and it then
    cannot be proven either way, and are reported."""
    if latest > stop:
        raise nv.Invalid(f"the pulse dated {latest} lies after {stop}, so the days up to {stop} are not proven empty")
    if latest <= prev:
        return
    if latest not in skipped:
        raise nv.Invalid(f"day {latest} has a pulse but is neither held nor skipped (the copy is incomplete)")
    unprovable.update(d for d in date_range(next_day(prev), prev_day(latest)) if d not in skipped)


def next_day(d):
    return (dt.date.fromisoformat(d) + dt.timedelta(1)).isoformat()


def compare_run4(days_path, headers, run4_path):
    """Compare with run 4's nist_daily.jsonl (fetch_daily_nist.py): same days with a header, same pulse."""
    with open(days_path, encoding="utf-8") as f:
        doc = nv.loads(f.read())
    mine = {e["day"]: e["header"] for e in doc["days"]}
    skipped = {s["day"]: s["reason"] for s in doc["skipped_days"]}
    theirs = {}
    with open(run4_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = nv.loads(line)
                if not r.get("noHeader"):
                    theirs[r["day"]] = r
    span = (min(theirs), max(theirs)) if theirs else (None, None)
    bad, expected = [], []
    for d in sorted(set(mine) | set(theirs)):
        if span[0] and not span[0] <= d <= span[1]:
            continue                            # outside run 4's range
        m, t = mine.get(d), theirs.get(d)
        if d in skipped and m is None:
            if t is not None:
                expected.append(d)              # a header in run 4, left out of the copy for a recorded reason
            continue
        if m is None or t is None or (m["chainIndex"], m["pulseIndex"]) != (t["chainIndex"], t["pulseIndex"]) \
                or m["outputValue"].lower() != t["outputValue"].lower():
            bad.append(d)
    for d in bad[:20]:
        m, t = mine.get(d), theirs.get(d)
        print(f"  differs: {d} copy={m and (m['chainIndex'], m['pulseIndex'])} "
              f"run4={t and (t['chainIndex'], t['pulseIndex'])}")
    for d in expected:
        print(f"  expected: {d} is in run 4 but skipped in the copy ({skipped[d] or 'no reason given'})")
    inside = sum(1 for d in mine if span[0] and span[0] <= d <= span[1])
    print(f"compared with {run4_path} ({span[0]} to {span[1]}): {inside} days in the copy, {len(theirs)} in run 4, "
          f"{len(bad)} differ" + (f" (and {len(expected)} skipped days expected)" if expected else ""))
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
    try:
        skips = read_skip_file(a.skips or DEFAULT_SKIPS)
        corrections = read_corrections(a.corrections or DEFAULT_CORRECTIONS)
    except OSError as e:
        sys.exit(f"cannot read the pinned skip or correction list: {e}")
    print("skips and corrections checked against:")
    print(list_fingerprint(a.skips or DEFAULT_SKIPS, "NIST_SKIPS_v1.txt"))
    print(list_fingerprint(a.corrections or DEFAULT_CORRECTIONS, "NIST_CORRECTIONS_v1.txt"))
    headers = check_days_file(a.file, listed, partial_ok=a.partial, skips_list=skips, corrections_list=corrections)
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
    f.add_argument("--first", help=f"first UTC day, YYYY-MM-DD (default and earliest {FIRST_DAY})")
    f.add_argument("--last", help="last UTC day, YYYY-MM-DD (default today, which is saved only "
                   "once its first pulse is out)")
    f.add_argument("--delay", type=float, default=0.2, help="seconds between requests (be polite)")
    f.add_argument("--base-url", default=BASE_URL)
    d = sub.add_parser("days")
    d.add_argument("--raw", default="nist_raw")
    d.add_argument("--out", default="nist_days.json")
    d.add_argument("--certs-out", default="nist_certs.txt")
    d.add_argument("--skip-day", action="append", metavar="DAY[=REASON]", help="leave a day out (repeatable); "
                   "recorded in the days file and shown by verify")
    d.add_argument("--skip-file", metavar="FILE", help="days to leave out, one per line with its reason (default: "
                   "NIST_SKIPS_v1.txt next to this tool)")
    d.add_argument("--corrections", metavar="FILE", help="pulses to hold as NIST signed them (default: "
                   "NIST_CORRECTIONS_v1.txt next to this tool)")
    v = sub.add_parser("verify")
    v.add_argument("file")
    v.add_argument("--certs", metavar="CERTS_TXT", help="the certificate list (default: copies/CERTS.txt next to "
                   "this tool); every certificate must be listed there")
    v.add_argument("--no-certs", action="store_true", help="self-check only: do not check certificates against a "
                   "list (not the v3 check)")
    v.add_argument("--partial", action="store_true", help="accept a copy that starts after the beacon's first day")
    v.add_argument("--skips", metavar="FILE", help="the pinned skip list (default: NIST_SKIPS_v1.txt next to this "
                   "tool); the copy's skips must be exactly its days and reasons within the copy's range")
    v.add_argument("--corrections", metavar="FILE", help="the pinned correction list (default: "
                   "NIST_CORRECTIONS_v1.txt next to this tool)")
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
