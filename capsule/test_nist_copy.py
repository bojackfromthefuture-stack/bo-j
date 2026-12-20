"""Checks for nist_verify.py and copy_nist.py: real Beacon 2.0 pulses verify offline against NIST's certificates
(signature, certificateId, outputValue), tampering is caught, and day proofs are built and checked as
CONVENTION_v3.txt section 5 says, on synthetic beacons signed with a throwaway test key and served by a local
stand-in. Standard library only."""
import copy
import datetime as dt
import glob
import hashlib
import http.server
import json
import pathlib
import random
import re
import struct
import threading
import time

import pytest

import copy_nist as cn
import nist_verify as nv
from test_curbyq_copy import _prime

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE / "testdata" / "nist"


def real(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))["pulse"]


@pytest.fixture(scope="module")
def keys():
    out = {}
    for path in sorted(glob.glob(str(DATA / "cert_*.pem"))):
        cid, key = nv.load_certificate(pathlib.Path(path).read_text(encoding="ascii"))
        assert pathlib.Path(path).name == f"cert_{cid[:16]}.pem"
        out[cid] = key
    return out


# ---- real pulses ----
def test_certificates_parse(keys):
    assert len(keys) >= 6 and all(n.bit_length() == 4096 and e == 65537 for n, e in keys.values())


@pytest.mark.parametrize("name", ["chain1_pulse1.json", "chain1_pulse2.json", "chain2_pulse1.json",
                                  "chain2_pulse1_before.json"])
def test_real_pulses_verify(keys, name):
    nv.check_pulse(real(name), keys)


def test_real_day_proofs(keys):
    assert cn.check_day({"day": "2018-07-23", "header": real("chain1_pulse1.json"), "before": None}, keys) == "7665"
    assert cn.check_day({"day": "2022-09-21", "header": real("chain2_pulse1.json"),
                         "before": real("chain2_pulse1_before.json")}, keys) == "7874"


@pytest.mark.parametrize("header,before,match", [
    ("chain1_pulse2.json", "chain1_pulse1.json", "not dated before the day"),
    ("chain1_pulse2.json", None, "not pulse 1 of chain 1"),
    ("chain2_pulse1.json", "chain1_pulse1.json", "not the one the 'previous' value names"),
])
def test_real_day_proofs_refused(keys, header, before, match):
    day = real(header)["timeStamp"][:10]
    with pytest.raises(nv.Invalid, match=match):
        cn.check_day({"day": day, "header": real(header), "before": before and real(before)}, keys)


def test_real_header_on_another_day_refused(keys):
    with pytest.raises(nv.Invalid, match="dated"):
        cn.check_day({"day": "2022-09-22", "header": real("chain2_pulse1.json"),
                      "before": real("chain2_pulse1_before.json")}, keys)


@pytest.mark.parametrize("field,change", [
    ("localRandomValue", lambda v: ("0" if v[0] != "0" else "1") + v[1:]),
    ("timeStamp", lambda v: v.replace("19:32", "19:33")),
    ("version", lambda v: v + " "),
    ("chainIndex", lambda v: v + 1),
    ("statusCode", lambda v: v + 1),
    ("precommitmentValue", lambda v: v[:-1] + ("0" if v[-1] != "0" else "1")),
])
def test_real_tamper_breaks_signature(keys, field, change):
    p = copy.deepcopy(real("chain2_pulse1.json"))
    p[field] = change(p[field])
    with pytest.raises(nv.Invalid, match="bad signature"):
        nv.check_pulse(p, keys)


def test_real_tamper_list_value_and_output(keys):
    p = copy.deepcopy(real("chain2_pulse1.json"))
    p["listValues"][0]["value"] = "00" * 64
    with pytest.raises(nv.Invalid, match="bad signature"):
        nv.check_pulse(p, keys)
    p = copy.deepcopy(real("chain2_pulse1.json"))
    p["outputValue"] = "00" * 64
    with pytest.raises(nv.Invalid, match="outputValue"):
        nv.check_pulse(p, keys)
    p = copy.deepcopy(real("chain2_pulse1.json"))
    p["listValues"][0]["uri"] = "https://example.org/x"            # not signed, and not used by the proof
    nv.check_pulse(p, keys)


def test_real_signature_tamper(keys):
    p = copy.deepcopy(real("chain1_pulse2.json"))
    sig = bytearray(bytes.fromhex(p["signatureValue"]))
    sig[-1] ^= 1
    p["signatureValue"] = sig.hex().upper()
    with pytest.raises(nv.Invalid, match="bad signature"):
        nv.check_pulse(p, keys)
    p = copy.deepcopy(real("chain1_pulse2.json"))
    n, e = keys[p["certificateId"]]
    k = (n.bit_length() + 7) // 8
    s2 = int(p["signatureValue"], 16) + n
    if s2.bit_length() <= 8 * k:                                        # s + n verifies under pow() alone
        p["signatureValue"] = s2.to_bytes(k, "big").hex()
        with pytest.raises(nv.Invalid, match="bad signature"):
            nv.check_pulse(p, keys)


def test_wrong_or_missing_certificate(keys):
    p = real("chain1_pulse1.json")
    with pytest.raises(nv.Invalid, match="no certificate"):
        nv.check_pulse(p, {})
    other = {p["certificateId"]: keys["ed8e1b9745e337e38745a54579d97b21562cb703e44926666a1d6499a9e3399448cdf6b1403ec0"
                                      "56314c129910e82b0e8af48c1e062a88828e178dfc82983c2b"]}
    with pytest.raises(nv.Invalid, match="bad signature"):
        nv.check_pulse(p, other)


def test_certificate_id_must_match(keys):
    pem = (DATA / "cert_5501e3d72bc42f3b.pem").read_text(encoding="ascii")
    cid = nv.load_certificate(pem)[0]
    with pytest.raises(nv.Invalid, match="not its certificateId"):
        cn.keys_from({"ab" * 64: pem})
    with pytest.raises(nv.Invalid, match="not listed"):
        cn.keys_from({cid: pem}, listed=set())
    assert cn.keys_from({cid: pem}, listed={cid})


def test_pulse_shape(keys):
    for edit in (lambda p: p.pop("uri"), lambda p: p.__setitem__("extra", 1),
                 lambda p: p["listValues"].reverse(), lambda p: p.__setitem__("cipherSuite", 1),
                 lambda p: p.__setitem__("pulseIndex", -1), lambda p: p.__setitem__("pulseIndex", True),
                 lambda p: p.__setitem__("outputValue", "zz"), lambda p: p.__setitem__("listValues", [])):
        p = copy.deepcopy(real("chain1_pulse2.json"))
        edit(p)
        with pytest.raises(nv.Invalid):
            nv.check_pulse(p, keys)


def test_duplicate_keys_refused():
    with pytest.raises(nv.Invalid, match="duplicate"):
        nv.loads('{"a":1,"a":2}')


# ---- synthetic beacon ----
def der(tag, body):
    n = len(body)
    if n < 0x80:
        return bytes([tag, n]) + body
    nb = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(nb)]) + nb + body


def der_int(v):
    b = v.to_bytes(v.bit_length() // 8 + 1, "big")
    return der(0x02, b)


def fake_certificate(n, e, serial):
    seq = lambda *xs: der(0x30, b"".join(xs))                  # noqa: E731
    rsa = seq(der(0x06, nv.RSA_OID), b"\x05\x00")
    name = seq(der(0x31, seq(der(0x06, bytes.fromhex("550403")), der(0x0C, b"test beacon"))))
    validity = seq(der(0x17, b"180101000000Z"), der(0x17, b"300101000000Z"))
    spki = seq(rsa, der(0x03, b"\x00" + seq(der_int(n), der_int(e))))
    tbs = seq(der(0xA0, der_int(2)), der_int(serial), seq(der(0x06, bytes.fromhex("2a864886f70d01010b")), b"\x05\x00"),
              name, validity, name, spki)
    body = seq(tbs, seq(der(0x06, bytes.fromhex("2a864886f70d01010b")), b"\x05\x00"), der(0x03, b"\x00" + b"\x01" * 8))
    import base64
    b64 = base64.b64encode(body).decode()
    return "-----BEGIN CERTIFICATE-----\n" + "\n".join(b64[i:i + 64] for i in range(0, len(b64), 64)) + \
        "\n-----END CERTIFICATE-----\n"


class FakeBeacon:
    """A Beacon 2.0 that emits pulses at given times, signed with a throwaway 1024-bit key."""

    def __init__(self, seed=1):
        rng = random.Random(seed)
        while True:
            p, q = _prime(512, rng), _prime(512, rng)
            phi = (p - 1) * (q - 1)
            if p != q and phi % 65537:
                break
        self.n, self.d = p * q, pow(65537, -1, phi)
        self.pem = fake_certificate(self.n, 65537, seed)
        self.cid = nv.load_certificate(self.pem)[0]
        self.keys = {self.cid: (self.n, 65537)}
        self.pulses = []                          # in emission order
        self.rng = rng

    def emit(self, ts, chain=None):
        last = self.pulses[-1] if self.pulses else None
        chain = chain or (last["chainIndex"] if last else 1)
        index = last["pulseIndex"] + 1 if last and last["chainIndex"] == chain else 1
        prev_value = last["outputValue"] if last else "00" * 64
        prev_uri = f"https://beacon.nist.gov/beacon/2.0/chain/{last['chainIndex']}/pulse/{last['pulseIndex']}" \
            if last else None
        p = {"uri": f"https://beacon.nist.gov/beacon/2.0/chain/{chain}/pulse/{index}", "version": "2.0",
             "cipherSuite": 0, "period": 60000, "certificateId": self.cid, "chainIndex": chain, "pulseIndex": index,
             "timeStamp": ts, "localRandomValue": self.rng.randbytes(64).hex().upper(),
             "external": {"sourceId": "00" * 64, "statusCode": 0, "value": "00" * 64},
             "listValues": [{"uri": prev_uri, "type": t, "value": prev_value.upper()} for t in nv.LIST_TYPES],
             "precommitmentValue": self.rng.randbytes(64).hex().upper(), "statusCode": 0}
        signed = nv.signed_bytes(dict(p, signatureValue="", outputValue=""))
        k = (self.n.bit_length() + 7) // 8
        t = nv.SHA512_PREFIX + hashlib.sha512(signed).digest()
        em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        sig = pow(int.from_bytes(em, "big"), self.d, self.n).to_bytes(k, "big")
        p["signatureValue"] = sig.hex().upper()
        p["outputValue"] = hashlib.sha512(signed + sig).hexdigest().upper()
        self.pulses.append(p)
        return p

    def resign(self, p):
        """Sign an edited pulse again (signature and outputValue)."""
        p = dict(p, signatureValue="", outputValue="")
        signed = nv.signed_bytes(p)
        k = (self.n.bit_length() + 7) // 8
        t = nv.SHA512_PREFIX + hashlib.sha512(signed).digest()
        em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        sig = pow(int.from_bytes(em, "big"), self.d, self.n).to_bytes(k, "big")
        p["signatureValue"] = sig.hex().upper()
        p["outputValue"] = hashlib.sha512(signed + sig).hexdigest().upper()
        return p

    def at_or_after(self, ms):
        for p in self.pulses:
            if dt.datetime.fromisoformat(p["timeStamp"][:-1]).replace(tzinfo=dt.timezone.utc).timestamp() * 1000 >= ms:
                return p
        return None

    def by_index(self, c, i):
        for p in self.pulses:
            if (p["chainIndex"], p["pulseIndex"]) == (c, i):
                return p
        return None


def genesis_beacon(seed=1):
    """A beacon whose chain 1 pulse 1 is the real genesis time, with days of pulses, an outage and a new chain."""
    b = FakeBeacon(seed)
    b.emit("2018-07-23T19:26:00.000Z")
    b.emit("2018-07-23T23:59:00.000Z")
    b.emit("2018-07-24T00:00:00.000Z")               # 24 Jul: header at 00:00
    b.emit("2018-07-24T12:00:00.000Z")
    b.emit("2018-07-25T00:03:00.000Z")               # 25 Jul: first pulse at 00:03
    b.emit("2018-07-27T10:00:00.000Z", chain=2)      # 26 Jul: no pulse; 27 Jul: new chain after the outage
    b.emit("2018-07-27T10:01:00.000Z")
    b.emit("2018-07-28T00:00:00.000Z")
    return b


# ---- stand-in API ----
class StandIn:
    def __init__(self, beacon, hook=None):
        self.beacon, self.hook, self.hits = beacon, hook, []
        stand_in = self

        class API(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                stand_in.hits.append(self.path)
                status, body = stand_in.answer(self.path)
                data = body if isinstance(body, bytes) else (json.dumps(body, indent=2).encode()
                                                            if not isinstance(body, str) else body.encode())
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), API)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def answer(self, path):
        if self.hook:
            got = self.hook(path)
            if got is not None:
                return got
        if self.beacon is None:
            return 404, b"not found"
        parts = path.strip("/").split("/")
        p = None
        if parts[:2] == ["pulse", "time"]:
            p = self.beacon.at_or_after(int(parts[2]))
        elif parts[0] == "chain" and parts[2] == "pulse":
            p = self.beacon.by_index(int(parts[1]), int(parts[3]))
        elif parts[0] == "certificate" and parts[1] == self.beacon.cid:
            return 200, self.beacon.pem
        return (200, {"pulse": p}) if p else (404, b"not found")

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(cn, "RETRY_DELAY", 0.001)


def run(api, tmp_path, *extra, last="2018-07-28"):
    raw = tmp_path / "raw"
    cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
             "--last", last, *extra])
    out, certs = tmp_path / "days.json", tmp_path / "certs.txt"
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs)])
    return raw, out, certs


def test_synthetic_fetch_days_verify(tmp_path, fast):
    b = genesis_beacon()
    api = StandIn(b)
    try:
        raw, out, certs = run(api, tmp_path)
    finally:
        api.close()
    doc = json.loads(out.read_text(encoding="utf-8"))
    got = [(e["day"], (e["header"]["chainIndex"], e["header"]["pulseIndex"]),
            e["before"] and (e["before"]["chainIndex"], e["before"]["pulseIndex"])) for e in doc["days"]]
    assert got == [("2018-07-23", (1, 1), None), ("2018-07-24", (1, 3), (1, 2)), ("2018-07-25", (1, 5), (1, 4)),
                   ("2018-07-27", (2, 1), (1, 5)), ("2018-07-28", (2, 3), (2, 2))]
    listed = cn.read_certs_list(str(certs))
    assert listed == {b.cid}
    headers = cn.check_days_file(str(out), listed)
    assert headers["2018-07-24"] == b.pulses[2]["outputValue"][:4].lower()
    raw_days = cn.saved(str(raw / "days.jsonl"), "day")
    assert raw_days["2018-07-26"]["noHeader"]
    assert raw_days["2018-07-26"]["after"]["timeStamp"] == "2018-07-27T10:00:00.000Z"
    assert raw_days["2018-07-26"]["before"]["timeStamp"] == "2018-07-25T00:03:00.000Z"


def test_walks_back_when_the_answer_is_not_the_first_pulse(tmp_path, fast):
    """If the 00:00 answer is a later pulse of the day, fetch walks back to the day's first pulse."""
    b = genesis_beacon(2)
    first = 1532390400000                                         # 2018-07-24 00:00
    api = StandIn(b, lambda p: (200, {"pulse": b.pulses[3]}) if p == f"/pulse/time/{first}" else None)
    try:
        _, out, _ = run(api, tmp_path)
    finally:
        api.close()
    day = [e for e in json.loads(out.read_text(encoding="utf-8"))["days"] if e["day"] == "2018-07-24"][0]
    assert (day["header"]["pulseIndex"], day["before"]["pulseIndex"]) == (3, 2)


def test_resume_and_ctrl_c_free_rerun(tmp_path, fast):
    b = genesis_beacon(3)
    api = StandIn(b)
    try:
        run(api, tmp_path, last="2018-07-25")
        n = len(api.hits)
        with open(tmp_path / "raw" / "days.jsonl", "a", encoding="utf-8") as f:
            f.write('{"day":"2018-07-26","noHe')                     # as if stopped mid-write
        run(api, tmp_path)
    finally:
        api.close()
    later = api.hits[n:]
    assert not any(h.startswith("/pulse/time/") and int(h.rsplit("/", 1)[1]) < 1532563200000 for h in later)
    assert len(cn.saved(str(tmp_path / "raw" / "days.jsonl"), "day")) == 6


def test_fetch_refuses_a_wrong_previous(tmp_path, fast):
    b = genesis_beacon(4)
    api = StandIn(b, lambda p: (200, {"pulse": b.pulses[0]}) if p == "/chain/1/pulse/4" else None)
    try:
        with pytest.raises(SystemExit, match="could not be fetched"):
            cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", api.url, "--delay", "0",
                     "--first", "2018-07-25", "--last", "2018-07-25"])
    finally:
        api.close()


def test_fetch_refuses_a_bad_certificate(tmp_path, fast):
    b, other = genesis_beacon(5), FakeBeacon(6)
    api = StandIn(b, lambda p: (200, other.pem) if p.startswith("/certificate/") else None)
    try:
        with pytest.raises(SystemExit, match="could not be fetched"):
            cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", api.url, "--delay", "0",
                     "--first", "2018-07-23", "--last", "2018-07-24"])
    finally:
        api.close()
    assert not (tmp_path / "raw" / "certs.jsonl").read_text(encoding="utf-8").strip()


def test_fetch_stops_when_the_beacon_is_down(tmp_path, fast):
    b = genesis_beacon(7)
    api = StandIn(b, lambda p: (500, b"down"))
    try:
        with pytest.raises(SystemExit, match="in a row"):
            cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", api.url, "--delay", "0",
                     "--first", "2018-07-23", "--last", "2018-12-31"])
    finally:
        api.close()
    days_asked = {h for h in api.hits if h.startswith("/pulse/time/")}
    assert len(days_asked) == cn.MAX_CONSECUTIVE_FAILED                # each failed day counted once


def test_fetch_refuses_a_day_not_begun(tmp_path):
    tomorrow = (dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(1)).isoformat()
    with pytest.raises(SystemExit, match="has not begun"):
        cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", "http://127.0.0.1:9", "--last", tomorrow])
    with pytest.raises(SystemExit, match="begins on 2018-07-23"):
        cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", "http://127.0.0.1:9", "--first", "2018-07-20"])


# ---- tampered days files ----
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("nist")
    b = genesis_beacon(8)
    api = StandIn(b)
    old = cn.RETRY_DELAY
    cn.RETRY_DELAY = 0.001
    try:
        _, out, certs = run(api, tmp)
    finally:
        cn.RETRY_DELAY = old
        api.close()
    return b, out.read_text(encoding="utf-8"), cn.read_certs_list(str(certs))


def edited(built, tmp_path, edit):
    b, text, listed = built
    doc = json.loads(text)
    edit(doc, b)
    path = tmp_path / "days.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path), listed


@pytest.mark.parametrize("edit,match", [
    (lambda d, b: d["days"][1].__setitem__("before", b.pulses[0]), "not the one the 'previous'"),
    (lambda d, b: d["days"][1].__setitem__("before", None), "not pulse 1 of chain 1"),
    (lambda d, b: d["days"][1].__setitem__("header", b.pulses[3]), "not dated before the day|names"),
    (lambda d, b: d["days"][1].__setitem__("day", "2018-07-25"), "dated"),
    (lambda d, b: d["days"].append(d["days"][1]), "out of order, repeated"),
    (lambda d, b: d["days"][0].__setitem__("extra", 1), "unexpected fields"),
    (lambda d, b: d.__setitem__("certificates", {}), "no certificate"),
    (lambda d, b: d.__setitem__("format", "x"), "not a NIST days file"),
    (lambda d, b: d["days"].__setitem__(2, 7), "outside the copy"),
    (lambda d, b: d["days"].pop(2), "day 2018-07-25 has a pulse but is neither held nor skipped"),
    (lambda d, b: d["days"].pop(0), "partial copy|genesis|2018-07-23 has a pulse"),
    (lambda d, b: d.__setitem__("last_day", "2018-07-30"), "'end' is missing"),
    (lambda d, b: d.__setitem__("first_day", "2018-07-24"), "partial copy"),
    (lambda d, b: d["skipped_days"].append({"day": "2018-07-24", "reason": "x"}), "skipped"),
    (lambda d, b: d.pop("end"), "not a NIST days file"),
    (lambda d, b: d["days"][2]["header"].__setitem__("pulseIndex", 99), "verifies against no certificate"),
])
def test_tampered_days_file(built, tmp_path, edit, match):
    path, listed = edited(built, tmp_path, edit)
    with pytest.raises(nv.Invalid, match=match):
        cn.check_days_file(path, listed)


def test_genesis_impostor_refused(tmp_path):
    """Only chain 1 pulse 1 at 2018-07-23T19:26:00.000Z may stand without a pulse before it."""
    b = FakeBeacon(9)
    b.emit("2018-07-23T19:27:00.000Z")
    with pytest.raises(nv.Invalid, match="not pulse 1 of chain 1"):
        cn.check_day({"day": "2018-07-23", "header": b.pulses[0], "before": None}, b.keys)


def test_certificate_not_in_certs_txt_refused(built, tmp_path):
    path, _ = edited(built, tmp_path, lambda d, b: None)
    with pytest.raises(nv.Invalid, match="not listed"):
        cn.check_days_file(path, certs_list={"00" * 64})


def test_cli_malformed_says_invalid(built, tmp_path):
    path, _ = edited(built, tmp_path, lambda d, b: d["days"][0].__setitem__("header", 7))
    with pytest.raises(SystemExit) as e:
        cn.main(["verify", path, "--no-certs"])
    assert str(e.value.code).startswith("INVALID")


def test_compare_with_run4(built, tmp_path, capsys):
    b, text, listed = built
    path = tmp_path / "days.json"
    path.write_text(text, encoding="utf-8")
    headers = cn.check_days_file(str(path), listed)
    rows = []
    for e in json.loads(text)["days"]:
        h = e["header"]
        rows.append({"day": e["day"], "chainIndex": h["chainIndex"], "pulseIndex": h["pulseIndex"],
                     "timeStamp": h["timeStamp"], "outputValue": h["outputValue"]})
    rows.insert(3, {"day": "2018-07-26", "noHeader": True, "returned": "2018-07-27T10:00:00.000Z"})
    run4 = tmp_path / "nist_daily.jsonl"
    run4.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert cn.compare_run4(str(path), headers, str(run4))
    rows[2] = dict(rows[2], pulseIndex=rows[2]["pulseIndex"] + 1)
    run4.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert not cn.compare_run4(str(path), headers, str(run4))


def test_der_strictness():
    with pytest.raises(nv.Invalid):
        nv.der_read(b"\x30\x81\x05abcde", 0)                       # non-minimal long length
    with pytest.raises(nv.Invalid):
        nv.der_read(b"\x30\x05abc", 0)                             # truncated
    with pytest.raises(nv.Invalid):
        nv.pem_to_der("no certificate here")


def test_serialization_layout():
    """The signed-field layout on a pulse with known values: lengths 4 bytes, indices 8, codes 4."""
    p = real("chain1_pulse1.json")
    s = nv.signed_bytes(p)
    uri = p["uri"].encode()
    assert s[:4] == struct.pack(">I", len(uri)) and s[4:4 + len(uri)] == uri
    assert len(s) == sum([4 + len(p["uri"]), 4 + len(p["version"]), 4, 4, 4 + 64, 8, 8, 4 + len(p["timeStamp"]),
                          4 + 64, 4 + 64, 4, 4 + 64, 5 * (4 + 64), 4 + 64, 4])


def test_speed(keys):
    p = real("chain2_pulse1.json")
    t = time.perf_counter()
    for _ in range(50):
        nv.check_pulse(p, keys)
    assert (time.perf_counter() - t) / 50 < 0.05


# ---- more real days: midnight headers, an outage inside a chain, the current certificate ----
@pytest.mark.parametrize("day,header,before,bits", [
    ("2018-07-24", "day_2018-07-24.json", "day_2018-07-24_before.json", "87ba"),
    ("2024-06-13", "day_2024-06-13.json", "day_2024-06-13_before.json", "a10f"),
    ("2021-01-04", "day_2021-01-01.json", "day_2021-01-01_before.json", "4381"),   # after Dec 31 09:01 - Jan 4
])
def test_more_real_day_proofs(keys, day, header, before, bits):
    assert cn.check_day({"day": day, "header": real(header), "before": real(before)}, keys) == bits


def test_every_sample_pulse_and_certificate(keys):
    names = sorted(p.name for p in DATA.glob("*.json"))
    used = {real(n)["certificateId"] for n in names}
    for n in names:
        nv.check_pulse(real(n), keys)
    assert used == set(keys) and len(names) == 12
    assert real("day_2021-01-01.json")["statusCode"] == 2                 # NIST marks the pulse after a gap


def real_api_hook(path):
    """NIST's real answers, byte for byte, for the four sample days."""
    files = {"/pulse/time/1532390400000": "day_2018-07-24.json", "/chain/1/pulse/274": "day_2018-07-24_before.json",
             "/pulse/time/1609459200000": "day_2021-01-01.json", "/pulse/time/1609545600000": "day_2021-01-01.json",
             "/pulse/time/1609632000000": "day_2021-01-01.json", "/pulse/time/1609718400000": "day_2021-01-01.json",
             "/chain/1/pulse/1191049": "day_2021-01-01_before.json",
             "/pulse/time/1718236800000": "day_2024-06-13.json", "/chain/2/pulse/851393": "day_2024-06-13_before.json"}
    if path in files:
        return 200, (DATA / files[path]).read_bytes()
    if path.startswith("/certificate/"):
        found = list(DATA.glob(f"cert_{path.rsplit('/', 1)[1][:16]}.pem"))
        if found:
            return 200, found[0].read_bytes()
    return 404, b"not found"


def test_real_answers_end_to_end(tmp_path, fast):
    """NIST's real answers: the outage of 2020-12-31 09:01 to 2021-01-04 18:03 leaves 1-3 Jan without a header,
    each proven empty by 4 Jan's pulse before, dated 31 Dec; and two midnight headers."""
    api = StandIn(None, real_api_hook)
    got = {}
    try:
        for first, last in (("2021-01-01", "2021-01-04"), ("2018-07-24", "2018-07-24"), ("2024-06-13", "2024-06-13")):
            raw = tmp_path / first
            cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", first,
                     "--last", last])
            out, certs = raw / "days.json", raw / "certs.txt"
            cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs)])
            with pytest.raises(SystemExit, match="partial copy"):
                cn.main(["verify", str(out), "--certs", str(certs)])
            cn.main(["verify", str(out), "--certs", str(certs), "--partial"])
            got.update(cn.check_days_file(str(out), cn.read_certs_list(str(certs)), partial_ok=True))
            if first == "2021-01-01":
                saved = cn.saved(str(raw / "days.jsonl"), "day")
                assert [d for d in sorted(saved) if saved[d].get("noHeader")] == ["2021-01-01", "2021-01-02",
                                                                                     "2021-01-03"]
                assert saved["2021-01-02"]["after"]["timeStamp"] == "2021-01-04T18:03:00.000Z"
    finally:
        api.close()
    assert got == {"2018-07-24": "87ba", "2021-01-04": "4381", "2024-06-13": "a10f"}


# ---- audit of f09603b ----
def test_verify_needs_a_certificate_list(built, tmp_path, monkeypatch):
    """M1: a days file signed with a forger's own certificate passes only a self-check, never the v3 check."""
    forger = FakeBeacon(20)
    forger.emit("2024-06-12T23:59:00.000Z")
    forger.emit("2024-06-13T00:00:00.000Z")
    doc = {"format": cn.FORMAT, "made_utc": "x", "source": "x", "first_day": "2024-06-13", "last_day": "2024-06-13",
           "skipped_days": [], "corrections": [], "certificates": {forger.cid: forger.pem}, "end": None, "empty": [],
           "days": [{"day": "2024-06-13", "header": forger.pulses[1], "before": forger.pulses[0]}]}
    path = tmp_path / "forged.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(cn, "DEFAULT_CERTS", str(tmp_path / "copies" / "CERTS.txt"))
    with pytest.raises(SystemExit, match="no certificate list"):
        cn.main(["verify", str(path), "--partial"])                      # no list: refuses to run
    real_list = tmp_path / "CERTS.txt"
    real_list.write_text("".join(f"{nv.load_certificate(p.read_text(encoding='ascii'))[0]}  NIST\n"
                                 for p in DATA.glob("cert_*.pem")), encoding="utf-8")
    with pytest.raises(SystemExit, match="not listed"):
        cn.main(["verify", str(path), "--certs", str(real_list), "--partial"])
    (tmp_path / "copies").mkdir()
    (tmp_path / "copies" / "CERTS.txt").write_text(real_list.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(SystemExit, match="not listed"):
        cn.main(["verify", str(path), "--partial"])                      # the default list is used
    cn.main(["verify", str(path), "--no-certs", "--partial"])            # only an explicit self-check passes


@pytest.mark.parametrize("hook_for,match", [
    (lambda b: {"/pulse/time/1532390400000": [(404, b"not found")]}, "skipped for now"),       # transient 404
])
def test_transient_404_is_retried_not_saved_as_no_header(tmp_path, fast, capsys, hook_for, match):
    """M2: a 404 for a past day fails the run and is asked again, instead of losing the day."""
    b = genesis_beacon(21)
    queue = hook_for(b)
    api = StandIn(b, lambda p: queue[p].pop(0) if queue.get(p) else None)
    try:
        with pytest.raises(SystemExit, match="could not be fetched"):
            cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", api.url, "--delay", "0",
                     "--first", "2018-07-23", "--last", "2018-07-28"])
        assert "2018-07-24" not in cn.saved(str(tmp_path / "raw" / "days.jsonl"), "day")
        _, out, _ = run(api, tmp_path)
    finally:
        api.close()
    assert "2018-07-24" in cn.check_days_file(str(out))


def test_wrong_later_answer_is_recovered(tmp_path, fast):
    """M2 / N-M1: a 00:00 answer from a later day is walked back to the day's first pulse, at any point in the
    range, the last day included."""
    b = genesis_beacon(22)
    later = {"/pulse/time/1532476800000": b.pulses[5],          # 25 Jul answered with the 27 Jul pulse
             "/pulse/time/1532649600000": b.pulses[7]}          # 27 Jul (the last day) answered with 28 Jul's
    api = StandIn(b, lambda p: (200, {"pulse": later[p]}) if p in later else None)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-27"])
    finally:
        api.close()
    out = tmp_path / "d.json"
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(tmp_path / "c.txt")])
    assert sorted(cn.check_days_file(str(out))) == ["2018-07-23", "2018-07-24", "2018-07-25", "2018-07-27"]


def test_wrong_empty_record_is_caught_by_days(tmp_path, fast, capsys):
    """A day saved as empty although it had a pulse (here a hand-made record) is refused by days."""
    b = genesis_beacon(27)
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-28"])
    finally:
        api.close()
    recs = [json.loads(x) for x in (raw / "days.jsonl").read_text(encoding="utf-8").splitlines()]
    for r in recs:
        if r["day"] == "2018-07-25":
            r.clear()
            r.update({"day": "2018-07-25", "noHeader": True, "after": b.pulses[5], "before": b.pulses[4]})
    (raw / "days.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    with pytest.raises(SystemExit, match="problems"):
        cn.main(["days", "--raw", str(raw), "--out", str(tmp_path / "d.json"), "--certs-out", str(tmp_path / "c.txt")])
    assert "2018-07-25: saved as having no header, but the pulses" in capsys.readouterr().out
    assert not (tmp_path / "d.json").exists()


def test_unfetched_days_and_all_problems_reported(tmp_path, fast, capsys):
    """L3: days lists every problem, not just the first, and writes nothing."""
    b = genesis_beacon(23)
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-28"])
    finally:
        api.close()
    lines = (raw / "days.jsonl").read_text(encoding="utf-8").splitlines()
    recs = [json.loads(x) for x in lines]
    recs = [r for r in recs if r["day"] != "2018-07-25"]                 # a day never fetched
    for r in recs:
        if r["day"] in ("2018-07-24", "2018-07-28"):
            r["header"]["statusCode"] += 1                               # two broken signatures
    (raw / "days.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    with pytest.raises(SystemExit, match="3 problems"):
        cn.main(["days", "--raw", str(raw), "--out", str(tmp_path / "d.json"), "--certs-out", str(tmp_path / "c.txt")])
    out = capsys.readouterr().out
    assert "never fetched" in out and out.count("verifies against no certificate the copy holds") == 2


def test_skip_day_is_recorded(tmp_path, fast, capsys):
    b = genesis_beacon(24)
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-28"])
    finally:
        api.close()
    out = tmp_path / "d.json"
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(tmp_path / "c.txt"),
             "--skip-day", "2018-07-24=test reason"])
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["skipped_days"] == [{"day": "2018-07-24", "reason": "test reason"}]
    assert "2018-07-24" not in {e["day"] for e in doc["days"]}
    capsys.readouterr()
    with pytest.raises(SystemExit, match="1 problems"):
        cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(tmp_path / "c.txt"),
                 "--skip-day", "2018-07-30"])
    assert "the skips name days that were never fetched: 2018-07-30" in capsys.readouterr().out


def test_previous_uri_fallback(tmp_path, fast):
    """L2: a pulse whose previous URI is unusual is still proven, by the pulse before it in the same chain."""
    b = genesis_beacon(25)
    p = b.pulses[2]                                                     # 2018-07-24 00:00, pulse 1/3
    for lv in p["listValues"]:
        lv["uri"] = "http://elsewhere.example/1/2"                      # not signed
    api = StandIn(b)
    try:
        _, out, _ = run(api, tmp_path)
    finally:
        api.close()
    assert "2018-07-24" in cn.check_days_file(str(out))


def test_certs_txt_format(tmp_path):
    """L1: ids in either case; comments; any other line is an error."""
    cid = "AB" * 64
    path = tmp_path / "CERTS.txt"
    path.write_text(f"# comment\n\n{cid}  NIST, fetched 2026-12-17\n{cid.lower()}\n", encoding="utf-8")
    assert cn.read_certs_list(str(path)) == {cid.lower()}
    for bad in (f"{cid}x\n", f"  {cid}\n", "REVOKED " + cid + "\n", cid[:-1] + "\n"):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(nv.Invalid, match="line 1"):
            cn.read_certs_list(str(path))


def test_empty_days_at_the_end_are_proven(tmp_path, fast, capsys):
    """N-M1: empty days at the end of the range are proven by the first pulse after them, held as 'end'."""
    b = FakeBeacon(26)
    b.emit("2018-07-23T19:26:00.000Z")
    b.emit("2018-07-23T20:00:00.000Z")
    b.emit("2018-07-26T09:00:00.000Z")
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-25"])
    finally:
        api.close()
    out = tmp_path / "d.json"
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(tmp_path / "c.txt")])
    assert "1 days with a header, 2 proven empty" in capsys.readouterr().out
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["last_day"] == "2018-07-25" and doc["end"]["after"]["timeStamp"] == "2018-07-26T09:00:00.000Z"
    cn.check_days_file(str(out))
    doc["end"]["after"] = doc["end"]["before"]                         # a pulse not after the last day
    out.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(nv.Invalid):
        cn.check_days_file(str(out))


def test_today_is_fetched_once_its_first_pulse_is_out(tmp_path, fast, capsys):
    """N-M3: the current UTC day can be held, as the last copy (31 Dec 2029) needs."""
    today = dt.datetime.now(dt.timezone.utc).date()
    b = FakeBeacon(28)
    b.emit("2018-07-23T19:26:00.000Z")
    b.emit(f"{today - dt.timedelta(1)}T23:59:00.000Z")
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0",
                 "--first", today.isoformat(), "--last", today.isoformat()])
        assert "today's first pulse is not out yet" in capsys.readouterr().out
        assert not cn.saved(str(raw / "days.jsonl"), "day")
        b.emit(f"{today}T00:00:00.000Z")
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0",
                 "--first", today.isoformat(), "--last", today.isoformat()])
    finally:
        api.close()
    rec = cn.saved(str(raw / "days.jsonl"), "day")[today.isoformat()]
    assert rec["header"]["timeStamp"].startswith(today.isoformat())


def test_404_at_the_end_of_the_range_says_why(tmp_path, fast):
    """N-L3: 404s only for the last days of the range point to the beacon having published nothing since."""
    b = genesis_beacon(29)
    api = StandIn(b)
    try:
        with pytest.raises(SystemExit, match="may have published nothing since"):
            cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", api.url, "--delay", "0",
                     "--first", "2018-07-23", "--last", "2018-07-30"])
    finally:
        api.close()


def test_verify_shows_skips_and_what_they_hide(tmp_path, fast, capsys):
    """N-M2 / N-L1: a skipped header day is listed by verify, with the days around it that cannot be proven."""
    b = genesis_beacon(30)
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-28"])
    finally:
        api.close()
    out, certs = tmp_path / "d.json", tmp_path / "c.txt"
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs),
             "--skip-day", "2018-07-27=signature fails (test)"])              # 26 Jul is empty, 27 Jul skipped
    capsys.readouterr()
    with pytest.raises(SystemExit, match="not the pinned skip list"):    # M1: a skip must be on the pinned list
        cn.main(["verify", str(out), "--certs", str(certs)])
    pinned = tmp_path / "skips.txt"
    pinned.write_text("2018-07-27  signature fails (other reason)\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="not the pinned skip list"):    # and with the same reason
        cn.main(["verify", str(out), "--certs", str(certs), "--skips", str(pinned)])
    pinned.write_text("2018-07-27  signature fails (test)\n", encoding="utf-8")
    cn.main(["verify", str(out), "--certs", str(certs), "--skips", str(pinned)])
    text = capsys.readouterr().out
    assert "skipped 2018-07-27: signature fails (test)" in text
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert [e["day"] for e in doc["empty"]] == ["2018-07-26"]          # proven by its own pair, held in the copy
    doc["empty"] = []
    out.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(nv.Invalid, match="neither held nor proven empty.*2018-07-26"):
        cn.check_days_file(str(out), cn.read_certs_list(str(certs)))


def test_certs_list_with_bom_and_source_recorded(tmp_path, fast):
    b = genesis_beacon(31)
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-24"])
        with pytest.raises(SystemExit, match="was fetched from"):
            cn.main(["fetch", "--raw", str(raw), "--base-url", "http://127.0.0.1:9", "--first", "2018-07-23",
                     "--last", "2018-07-24"])
    finally:
        api.close()
    out, certs = tmp_path / "d.json", tmp_path / "c.txt"
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs)])
    assert json.loads(out.read_text(encoding="utf-8"))["source"] == api.url
    assert f"served at {api.url}/certificate/{b.cid}" in certs.read_text(encoding="utf-8")
    certs.write_bytes(b"\xef\xbb\xbf" + certs.read_bytes())
    assert cn.read_certs_list(str(certs)) == {b.cid}


def test_note_pins_the_files_it_names(keys):
    """NIST_NOTE_v1.txt (to be timestamped) gives the SHA-256 of nist_verify.py and of the 12 samples, and the six
    certificate ids; they must match the files exactly."""
    note = (HERE / "NIST_NOTE_v1.txt").read_text(encoding="ascii")
    pinned = dict((name, h) for h, name in re.findall(r"^\s+([0-9a-f]{64})  (\S+\.json)$", note, re.M))
    assert len(pinned) == 12
    for name, h in pinned.items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == h, name
    m = re.search(r"nist_verify\.py implements exactly this; its SHA-256, as stored in the repository \(LF\s+line "
                  r"ends\), is ([0-9a-f]{64})", note)
    assert m and hashlib.sha256((HERE / "nist_verify.py").read_bytes()).hexdigest() == m.group(1)
    assert set(re.findall(r"^\s+([0-9a-f]{128})$", note, re.M)) == set(keys)


def test_days_hidden_behind_a_skip_refused(built, tmp_path):
    """R-M1: a hand edit keeping 23 and 28 Jul and skipping 27 Jul cannot hide 24-26 Jul."""
    def hide(d, b):
        d["days"] = [d["days"][0], d["days"][-1]]
        d["skipped_days"] = [{"day": "2018-07-27", "reason": "x"}]
    path, listed = edited(built, tmp_path, hide)
    with pytest.raises(nv.Invalid, match="neither held nor proven empty"):
        cn.check_days_file(path, listed)


def test_empty_pair_for_a_day_with_a_pulse_refused(built, tmp_path):
    """An 'empty' proof can only be made for a day with no pulse: consecutive signed pulses must span it."""
    def fake(d, b):
        d["days"] = [x for x in d["days"] if x["day"] != "2018-07-25"]
        d["skipped_days"] = [{"day": "2018-07-27", "reason": "x"}]
        d["empty"] = [{"day": "2018-07-25", "after": b.pulses[4], "before": b.pulses[3]}]
    path, listed = edited(built, tmp_path, fake)
    with pytest.raises(nv.Invalid, match="do not span the day"):
        cn.check_days_file(path, listed)


def test_short_copy_warns(built, tmp_path, capsys):
    """R-L1: a copy that ends long before the date it says it was made on is flagged."""
    path, listed = edited(built, tmp_path, lambda d, b: d.__setitem__("made_utc", "2026-12-17T00:00:00Z"))
    cn.check_days_file(path, listed)
    assert "WARNING: the copy says it was made on 2026-12-17 but ends on 2018-07-28" in capsys.readouterr().out


def test_copy_one_day_short_warns(built, tmp_path, capsys):
    """L-1 (audit of PR #33): a copy holds every day up to and including the day it was made (section 7), so a
    copy made the day after its last day is flagged too; one made on its last day is not."""
    path, listed = edited(built, tmp_path, lambda d, b: d.__setitem__("made_utc", "2018-07-29T00:10:00Z"))
    cn.check_days_file(path, listed)
    assert "WARNING: the copy says it was made on 2018-07-29 but ends on 2018-07-28" in capsys.readouterr().out
    path, listed = edited(built, tmp_path, lambda d, b: d.__setitem__("made_utc", "2018-07-28T23:00:00Z"))
    cn.check_days_file(path, listed)
    assert "WARNING" not in capsys.readouterr().out


def test_fetch_defaults_to_today():
    """L-1: fetch's default last day is today (saved once its first pulse is out), not yesterday."""
    import inspect
    assert "else today " in inspect.getsource(cn.cmd_fetch)


def test_today_answered_with_the_latest_pulse_is_not_out_yet(tmp_path, fast, capsys):
    """R-L2: if the beacon answers today's 00:00 with its latest pulse (dated yesterday), nothing fails."""
    today = dt.datetime.now(dt.timezone.utc).date()
    b = FakeBeacon(32)
    b.emit("2018-07-23T19:26:00.000Z")
    b.emit(f"{today - dt.timedelta(1)}T23:59:00.000Z")
    api = StandIn(b, lambda p: (200, {"pulse": b.pulses[-1]}) if p.startswith("/pulse/time/") else None)
    try:
        cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--base-url", api.url, "--delay", "0",
                 "--first", today.isoformat(), "--last", today.isoformat()])
    finally:
        api.close()
    assert "today's first pulse is not out yet" in capsys.readouterr().out


# ---- NIST's anomalies (NIST_NOTE_v1_A.txt) ----
ANOM = HERE / "testdata" / "nist_anomalies"


def anom(name):
    return json.loads((ANOM / name).read_text(encoding="utf-8"))["pulse"]


@pytest.fixture(scope="module")
def all_keys(keys):
    out = dict(keys)
    cid, key = nv.load_certificate((ANOM / "cert_87f27f431da3f584.pem").read_text(encoding="ascii"))
    out[cid] = key
    return out


def test_pulse_signed_by_another_held_certificate(all_keys):
    """2026-09-03 23:59 to 2026-10-23: the pulses name 87f27f43... (RSA-2048) but are signed with the key of
    5b6386e6... (RSA-4096). v3 (iii) asks for a certificate the copy holds, not the one named: they pass."""
    h, b = anom("chain2_pulse1925906.json"), anom("chain2_pulse1925905.json")
    named = h["certificateId"].lower()
    assert named.startswith("87f27f43") and all_keys[named][0].bit_length() == 2048
    assert cn.check_pulse(h, all_keys).startswith("5b6386e6")
    assert cn.check_day({"day": "2026-09-04", "header": h, "before": b}, all_keys) == h["outputValue"][:4].lower()
    with pytest.raises(nv.Invalid, match="no certificate the copy holds"):
        cn.check_pulse(h, {named: all_keys[named]})                     # without 5b6386e6... it fails
    with pytest.raises(nv.Invalid, match="bad signature"):
        nv.check_pulse(h, all_keys)                                    # the pinned verifier, named key only


def test_trying_other_keys_masks_nothing_else(all_keys):
    """Trying other certificates only answers a failed signature: a wrong outputValue or a malformed pulse is still
    refused at once."""
    h = copy.deepcopy(anom("chain2_pulse1925906.json"))
    h["outputValue"] = "00" * 64
    with pytest.raises(nv.Invalid, match="outputValue"):
        cn.check_pulse(h, all_keys)
    h = copy.deepcopy(anom("chain2_pulse1925906.json"))
    h["cipherSuite"] = 1
    with pytest.raises(nv.Invalid, match="cipherSuite"):
        cn.check_pulse(h, all_keys)


@pytest.mark.parametrize("name", ["chain2_pulse34731.json", "chain2_pulse67130.json"])
def test_served_content_does_not_match_the_signature(all_keys, name):
    """2022-10-25 16:33 to 2022-11-01, and 2022-11-21 14:21: the signature opens with the named key (ed8e1b97...) as
    a valid PKCS#1 v1.5 block, but the digest inside is not SHA-512 of the served fields, and outputValue does not
    match them either. Such a pulse fails v3 (iii) under every certificate."""
    p = anom(name)
    with pytest.raises(nv.Invalid, match="no certificate the copy holds|outputValue"):
        cn.check_pulse(p, all_keys)
    n, e = all_keys[p["certificateId"].lower()]
    em = pow(int(p["signatureValue"], 16), e, n).to_bytes(512, "big")
    assert em.startswith(b"\x00\x01\xff") and em[-83:-64] == nv.SHA512_PREFIX
    signed = nv.signed_bytes(p)
    assert em[-64:] != hashlib.sha512(signed).digest()
    assert hashlib.sha512(signed + bytes.fromhex(p["signatureValue"])).hexdigest() != p["outputValue"].lower()


def test_the_pulse_before_the_outage_is_fine(all_keys):
    p, q = anom("chain2_pulse34730.json"), anom("chain2_pulse34731.json")
    assert cn.check_pulse(p, all_keys).startswith("ed8e1b97")
    assert q["listValues"][0]["value"].lower() == p["outputValue"].lower()    # the chain link itself holds


def test_unlinked_restart_is_saved_and_must_be_skipped(tmp_path, fast):
    """2022-11-21 14:21: pulse 2/67130 names no previous pulse (all zeros, no URI) and 2/67129 is not available.
    fetch saves both days as unlinked without asking for 2/67129; days refuses them unless they are skipped."""
    body = (ANOM / "chain2_pulse67130.json").read_bytes()
    ms = {str(cn.day_ms(dt.date(2022, 11, d))) for d in (20, 21)}
    cert = (DATA / "cert_ed8e1b9745e337e3.pem").read_bytes()
    api = StandIn(None, lambda p: (200, body) if p.startswith("/pulse/time/") and p.rsplit("/", 1)[1] in ms
                  else (200, cert) if p.startswith("/certificate/ed8e1b97")
                  else (404, (ANOM / "chain2_pulse67129_answer.txt").read_bytes()))
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2022-11-20",
                 "--last", "2022-11-21"])
    finally:
        api.close()
    assert not any("/chain/" in h for h in api.hits)                   # 2/67129 is never asked for
    saved = cn.saved(str(raw / "days.jsonl"), "day")
    assert saved["2022-11-20"]["noHeader"] and saved["2022-11-20"]["unlinked"] and saved["2022-11-20"]["before"] is None
    assert saved["2022-11-21"]["header"]["pulseIndex"] == 67130 and saved["2022-11-21"]["unlinked"]
    with pytest.raises(nv.Invalid, match="cannot be proven empty.*unlinked restart"):
        cn.check_empty(saved["2022-11-20"], {})


def test_skip_file_lets_a_copy_through_and_verify_shows_it(tmp_path, fast, capsys):
    b = genesis_beacon(40)
    restart = copy.deepcopy(b.pulses[2])                                # 24 Jul 00:00 restarts unlinked
    for lv in restart["listValues"]:
        lv["value"], lv["uri"] = "00" * 64, None
    b.pulses[2] = b.resign(restart)
    for i in range(3, len(b.pulses)):                                   # re-link the rest of the chain to it
        q = copy.deepcopy(b.pulses[i])
        for lv in q["listValues"]:
            lv["value"] = b.pulses[i - 1]["outputValue"]
        b.pulses[i] = b.resign(q)
    api = StandIn(b)
    raw = tmp_path / "raw"
    cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
             "--last", "2018-07-24"])
    out, certs, skips = tmp_path / "d.json", tmp_path / "c.txt", tmp_path / "skips.txt"
    with pytest.raises(SystemExit, match="1 problems"):
        cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs)])
    assert "2018-07-24: no pulse before the header, and the header is not pulse 1 of chain 1" in capsys.readouterr().out
    skips.write_text("# test\n2018-07-24  restarts with no previous pulse (test)\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="1 problems"):              # the last day of a copy must be held
        cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs), "--skip-file", str(skips)])
    assert "the last day (2018-07-24) cannot be skipped" in capsys.readouterr().out
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-25",
                 "--last", "2018-07-25"])
    finally:
        api.close()
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs), "--skip-file", str(skips)])
    capsys.readouterr()
    cn.main(["verify", str(out), "--certs", str(certs), "--skips", str(skips)])
    text = capsys.readouterr().out
    assert "skipped 2018-07-24: restarts with no previous pulse (test)" in text
    assert "1 skipped" in text


def test_skip_file_format(tmp_path):
    path = tmp_path / "skips.txt"
    path.write_text("\ufeff# c\n\n2022-10-16  no pulse\n2022-10-17\tsecond reason \n", encoding="utf-8")
    assert cn.read_skip_file(str(path)) == {"2022-10-16": "no pulse", "2022-10-17": "second reason"}
    for bad, match in (("2022-10-16\n", "not a day followed by a reason"),
                       ("2022-10-16  a\n2022-10-16  b\n", "given twice"),
                       ("2022-02-30  a\n", "not a date"),
                       (" 2022-10-16  a\n", "not a day followed")):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(nv.Invalid, match=match):
            cn.read_skip_file(str(path))


def test_project_skip_list():
    """NIST_SKIPS_v1.txt: the 2 days of NIST_NOTE_v1_A.txt section 3, each with a reason."""
    skips = cn.read_skip_file(str(HERE / "NIST_SKIPS_v1.txt"))
    assert sorted(skips) == ["2022-11-20", "2022-11-21"] and all(skips.values())


def test_compare_run4_expects_skipped_days(built, tmp_path, capsys):
    b, text, listed = built
    doc = json.loads(text)
    doc["skipped_days"] = [{"day": "2018-07-24", "reason": "test"}]
    doc["days"] = [e for e in doc["days"] if e["day"] != "2018-07-24"]
    path = tmp_path / "d.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    rows = [{"day": e["day"], "chainIndex": e["header"]["chainIndex"], "pulseIndex": e["header"]["pulseIndex"],
             "outputValue": e["header"]["outputValue"]} for e in json.loads(text)["days"]]
    run4 = tmp_path / "nist_daily.jsonl"
    run4.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert cn.compare_run4(str(path), {}, str(run4))
    assert "expected: 2018-07-24 is in run 4 but skipped in the copy (test)" in capsys.readouterr().out


def test_note_a_pins_the_files_it_names():
    """NIST_NOTE_v1_A.txt (to be timestamped) gives the SHA-256 of the skip list and of each evidence file."""
    note = (HERE / "NIST_NOTE_v1_A.txt").read_text(encoding="ascii")
    pinned = dict((name, h) for h, name in re.findall(r"^\s+([0-9a-f]{64})  (\S+)$", note, re.M))
    assert sorted(pinned) == sorted(p.name for p in ANOM.iterdir())
    for name, h in pinned.items():
        assert hashlib.sha256((ANOM / name).read_bytes()).hexdigest() == h, name
    for name in ("NIST_SKIPS_v1.txt", "NIST_CORRECTIONS_v1.txt"):
        m = re.search(re.escape(name) + r" lists .*?its SHA-256 is\s+([0-9a-f]{64})", note, re.S)
        assert m and hashlib.sha256((HERE / name).read_bytes()).hexdigest() == m.group(1), name


# ---- corrections: pulses held as NIST signed them (NIST_NOTE_v1_A.txt section 2) ----
def test_project_corrections_restore_the_signed_month(all_keys):
    """NIST_CORRECTIONS_v1.txt: 15 pulses from 2/34731 to 2/43811, their month value restored to that of 2/13228.
    On the real evidence pulse 2/34731 then verifies, and its outputValue (the header bits) is unchanged."""
    corr = cn.read_corrections(str(HERE / "NIST_CORRECTIONS_v1.txt"))
    assert len(corr) == 15 and min(corr) == (2, 34731) and max(corr) == (2, 43811)
    assert {v[0] for v in corr.values()} == {"month"} and len({v[1:] for v in corr.values()}) == 1
    p = anom("chain2_pulse34731.json")
    with pytest.raises(nv.Invalid):
        cn.check_pulse(p, all_keys)
    rec, applied, problems = {"day": "2022-10-25", "header": copy.deepcopy(p)}, {}, []
    cn.apply_corrections(rec, corr, applied, problems)
    assert not problems and applied[(2, 34731)]["field"] == "month"
    assert cn.check_pulse(rec["header"], all_keys).startswith("ed8e1b97")
    assert rec["header"]["outputValue"] == p["outputValue"]
    assert rec["header"]["listValues"][3]["value"].lower() == corr[(2, 34731)][2]
    assert p["listValues"][4]["value"] == rec["header"]["listValues"][4]["value"]     # nothing else changed


def test_correction_needs_the_listed_served_value(all_keys):
    corr = cn.read_corrections(str(HERE / "NIST_CORRECTIONS_v1.txt"))
    p = copy.deepcopy(anom("chain2_pulse34731.json"))
    p["listValues"][3]["value"] = "11" * 64
    rec, applied, problems = {"day": "2022-10-25", "header": p}, {}, []
    cn.apply_corrections(rec, corr, applied, problems)
    assert problems and "not the value the correction list gives" in problems[0] and not applied


def test_corrections_file_format(tmp_path):
    path = tmp_path / "c.txt"
    a, b = "ab" * 64, "cd" * 64
    path.write_text(f"# c\n2 5 month {a} {b}\n", encoding="utf-8")
    assert cn.read_corrections(str(path)) == {(2, 5): ("month", a, b)}
    for bad, match in ((f"2 5 month {a} {a}\n", "the same"), (f"2 5 month {a} {b}\n2 5 day {a} {b}\n", "twice"),
                       (f"2 5 week {a} {b}\n", "not: chain"), (f"2 5 month {a}\n", "not: chain")):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(nv.Invalid, match=match):
            cn.read_corrections(str(path))


def test_served_value_differs_end_to_end(tmp_path, fast, capsys):
    """A synthetic beacon serves a wrong list value on one pulse: days refuses it, holds it as signed with a
    correction list, and verify accepts the copy only with that list."""
    b = genesis_beacon(41)
    wrong = copy.deepcopy(b.pulses[3])                                # 24 Jul 12:00, the pulse before 25 Jul
    signed_month = wrong["listValues"][3]["value"]
    wrong["listValues"][3]["value"] = "EE" * 64                        # served, not signed
    served = copy.deepcopy(b.pulses)
    served[3] = wrong
    b.pulses = served
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-28"])
    finally:
        api.close()
    out, certs, corr, none = tmp_path / "d.json", tmp_path / "c.txt", tmp_path / "corr.txt", tmp_path / "none.txt"
    none.write_text("# none\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="1 problems"):
        cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs), "--corrections", str(none)])
    corr.write_text(f"1 4 month {'EE' * 64} {signed_month}\n", encoding="utf-8")
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs), "--corrections", str(corr)])
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["corrections"] == [{"chainIndex": 1, "pulseIndex": 4, "field": "month", "served": "ee" * 64}]
    capsys.readouterr()
    cn.main(["verify", str(out), "--certs", str(certs), "--corrections", str(corr)])
    assert "1 pulses held as NIST signed them" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="not the pinned correction list"):
        cn.main(["verify", str(out), "--certs", str(certs), "--corrections", str(none)])


def test_every_restored_pulse_must_be_recorded(tmp_path, fast, capsys):
    """L1 (re-review of cd95a96): a copy cannot hold a restored pulse without recording it, or record it twice;
    verify prints the lists' SHA-256 and flags lists other than the pinned ones (L3)."""
    b = genesis_beacon(42)
    wrong = copy.deepcopy(b.pulses[3])
    signed_month = wrong["listValues"][3]["value"]
    wrong["listValues"][3]["value"] = "EE" * 64
    b.pulses = b.pulses[:3] + [wrong] + b.pulses[4:]
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-28"])
    finally:
        api.close()
    out, certs, corr = tmp_path / "d.json", tmp_path / "c.txt", tmp_path / "corr.txt"
    corr.write_text(f"1 4 month {'EE' * 64} {signed_month}\n", encoding="utf-8")
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs), "--corrections", str(corr)])
    doc = json.loads(out.read_text(encoding="utf-8"))
    for edit, match in ((lambda d: d.__setitem__("corrections", []), "does not record the correction"),
                        (lambda d: d["corrections"].append(d["corrections"][0]), "recorded twice")):
        bad = copy.deepcopy(doc)
        edit(bad)
        out.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(SystemExit, match=match):
            cn.main(["verify", str(out), "--certs", str(certs), "--corrections", str(corr)])
    out.write_text(json.dumps(doc), encoding="utf-8")
    capsys.readouterr()
    cn.main(["verify", str(out), "--certs", str(certs), "--corrections", str(corr)])
    text = capsys.readouterr().out
    assert f"SHA-256 {hashlib.sha256(corr.read_bytes()).hexdigest()}" in text
    assert "WARNING: this is not the NIST_CORRECTIONS_v1.txt that NIST_NOTE_v1_A.txt pins" in text
    assert "WARNING: this is not the NIST_SKIPS_v1.txt" not in text          # the default list is the pinned one


def test_pinned_list_hashes_match_note_a():
    note = (HERE / "NIST_NOTE_v1_A.txt").read_text(encoding="ascii")
    for name, h in cn.PINNED_LISTS.items():
        assert h in note and hashlib.sha256((HERE / name).read_bytes()).hexdigest() == h


def _fetch_genesis(tmp_path, b):
    api = StandIn(b)
    raw = tmp_path / "raw"
    try:
        cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", "2018-07-23",
                 "--last", "2018-07-28"])
    finally:
        api.close()
    return raw


def test_pinned_pulse_already_served_signed_is_recorded(tmp_path, fast):
    """L-1 (re-review of a122e40): if NIST serves the signed value, days still records the pinned correction,
    so the copy passes days and verify; a removed entry is still refused."""
    b = genesis_beacon(42)
    raw = _fetch_genesis(tmp_path, b)
    out, certs, corr = tmp_path / "d.json", tmp_path / "c.txt", tmp_path / "corr.txt"
    corr.write_text(f"1 4 month {'EE' * 64} {b.pulses[3]['listValues'][3]['value']}\n", encoding="utf-8")
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs), "--corrections", str(corr)])
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["corrections"] == [{"chainIndex": 1, "pulseIndex": 4, "field": "month", "served": "ee" * 64}]
    cn.main(["verify", str(out), "--certs", str(certs), "--corrections", str(corr)])
    doc["corrections"] = []
    out.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(SystemExit, match="does not record the correction"):
        cn.main(["verify", str(out), "--certs", str(certs), "--corrections", str(corr)])


def test_days_writes_nothing_when_its_check_fails(tmp_path, fast, monkeypatch):
    """N-1 (re-review of a122e40): files that fail days' own re-read check are not left behind."""
    raw = _fetch_genesis(tmp_path, genesis_beacon(42))
    out, certs = tmp_path / "d.json", tmp_path / "c.txt"

    def broken(*args, **kw):
        raise nv.Invalid("simulated failure")
    monkeypatch.setattr(cn, "check_days_file", broken)
    with pytest.raises((SystemExit, nv.Invalid)):
        cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs)])
    assert sorted(x.name for x in tmp_path.iterdir()) == ["raw"]
