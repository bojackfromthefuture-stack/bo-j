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
    ("chain2_pulse1.json", "chain1_pulse1.json", "not the one the header's 'previous' value names"),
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
    assert raw_days["2018-07-26"]["noHeader"] and raw_days["2018-07-26"]["returned"] == "2018-07-27T10:00:00.000Z"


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


def test_fetch_refuses_an_unfinished_day(tmp_path):
    with pytest.raises(SystemExit, match="has not ended"):
        cn.main(["fetch", "--raw", str(tmp_path / "raw"), "--last", dt.datetime.now(dt.timezone.utc).date().isoformat()])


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
    (lambda d, b: d["days"][1].__setitem__("before", b.pulses[0]), "not the one the header's 'previous'"),
    (lambda d, b: d["days"][1].__setitem__("before", None), "not pulse 1 of chain 1"),
    (lambda d, b: d["days"][1].__setitem__("header", b.pulses[3]), "not dated before the day|names"),
    (lambda d, b: d["days"][1].__setitem__("day", "2018-07-25"), "dated"),
    (lambda d, b: d["days"].append(d["days"][1]), "two entries"),
    (lambda d, b: d["days"][0].__setitem__("extra", 1), "unexpected fields"),
    (lambda d, b: d.__setitem__("certificates", {}), "no certificate"),
    (lambda d, b: d.__setitem__("format", "x"), "not a NIST days file"),
    (lambda d, b: d["days"].__setitem__(2, 7), "malformed|unexpected"),
    (lambda d, b: d["days"][2]["header"].__setitem__("pulseIndex", 99), "bad signature"),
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
        cn.main(["verify", path])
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
             "/pulse/time/1609459200000": "day_2021-01-01.json", "/pulse/time/1609718400000": "day_2021-01-01.json",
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
    api = StandIn(None, real_api_hook)
    raw = tmp_path / "raw"
    try:
        for d in ("2018-07-24", "2021-01-01", "2021-01-04", "2024-06-13"):
            cn.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--delay", "0", "--first", d, "--last", d])
    finally:
        api.close()
    saved = cn.saved(str(raw / "days.jsonl"), "day")
    assert saved["2021-01-01"] == {"day": "2021-01-01", "noHeader": True, "returned": "2021-01-04T18:03:00.000Z"}
    out, certs = tmp_path / "days.json", tmp_path / "certs.txt"
    cn.main(["days", "--raw", str(raw), "--out", str(out), "--certs-out", str(certs)])
    headers = cn.check_days_file(str(out), cn.read_certs_list(str(certs)))
    assert headers == {"2018-07-24": "87ba", "2021-01-04": "4381", "2024-06-13": "a10f"}
    assert len(json.loads(out.read_text(encoding="utf-8"))["certificates"]) == 3
