"""Checks for twine_verify.py and copy_curbyq.py: real CURBy-Q pulses verify offline (CID and RS256 signature),
tampering is caught, DAG-CBOR follows the spec, and day runs are built and checked as CONVENTION_v3.txt section 5
says, on synthetic chains signed with a throwaway test key. Standard library only."""
import base64
import copy
import hashlib
import http.server
import json
import pathlib
import random
import threading

import pytest

import copy_curbyq as cc
import twine_verify as tv

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE / "testdata" / "curbyq"
SAMPLE_SHA256 = {  # the six files as fetched from api.entwine.me on 2026-12-15
    "chain.json": "d6d9c957",
    "pulse0.json": "4f8035cb",
    "pulse5.json": "11ac0f43",
    "round0.json": "098618a2",
    "round1.json": "d8a23b24",
    "round_latest.json": "b70ec1f7",
}


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def chain():
    return tv.check_chain_record(load("chain.json"), cc.CHAIN_CID)


# ---- real pulses ----
def test_samples_unchanged():
    for name, prefix in SAMPLE_SHA256.items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest().startswith(prefix), name


def test_chain_record_is_curbyq(chain):
    cid, key = chain
    assert str(cid) == cc.CHAIN_CID
    assert key["kty"] == "RSA" and key["e"] == "AQAB"


@pytest.mark.parametrize("name", ["round0.json", "round1.json", "round_latest.json"])
def test_real_rounds_verify(chain, name):
    cid, key = chain
    idx = [tv.check_pulse(p, cid, key)[1]["index"] for p in load(name)]
    assert idx == sorted(idx) and idx[-1] - idx[0] == 2


def test_single_pulse_endpoint_matches_round(chain):
    cid, key = chain
    assert load("pulse0.json") == load("round0.json")[0]
    assert load("pulse5.json") == load("round1.json")[2]
    assert str(tv.check_pulse(load("pulse5.json"), cid, key)[0]) == \
        "bafyriqeydseiajd7nrnuqvd6rr6uhxbseq7jltnk4kstaulcy57nlnyqo373xi3etxr5nj5wqkaauuob64dfwg4eodmskmlgnfcw4riq7k5wo"


def test_real_links(chain):
    cid, key = chain
    pulses = load("round0.json") + load("round1.json")
    cids = [tv.check_pulse(p, cid, key)[0] for p in pulses]
    for k in range(1, 6):
        assert tv.from_dag_json(pulses[k]["data"]["content"]["links"][0]) == cids[k - 1]
    latest = load("round_latest.json")
    assert len(latest[1]["data"]["content"]["links"]) > 1          # skip links after links[0]


def test_real_day_run(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "chain.json").write_text((DATA / "chain.json").read_text(encoding="utf-8"), encoding="utf-8")
    with open(raw / "rounds.jsonl", "w", encoding="utf-8") as f:
        for n, name in [(0, "round0.json"), (1, "round1.json")]:
            f.write(json.dumps({"round": n, "body": (DATA / name).read_text(encoding="utf-8")}) + "\n")
    runs = cc.build_runs(load("chain.json"), cc.load_pulses(str(raw)))
    assert [(d, [p["data"]["content"]["index"] for p in ps]) for d, ps, _ in runs] == [("2023-10-26", [0, 1, 2])]
    out = tmp_path / "runs.json"
    cc.dump_runs(str(out), load("chain.json"), runs, "2026-12-16T00:00:00Z")
    assert cc.check_runs_file(str(out), quiet=True) == {"2023-10-26": "ad85"}


# ---- tampering with real pulses ----
def tampered(fn, name="round1.json", k=2):
    obj = copy.deepcopy(load(name)[k])
    fn(obj)
    return obj


def test_tamper_randomness(chain):
    def f(o):
        b = bytearray(base64.b64decode(o["data"]["content"]["payload"]["randomness"]["/"]["bytes"] + "=="))
        b[0] ^= 1
        o["data"]["content"]["payload"]["randomness"]["/"]["bytes"] = base64.b64encode(b).decode().rstrip("=")
    with pytest.raises(tv.Invalid, match="CID mismatch"):
        tv.check_pulse(tampered(f), *chain)


def test_tamper_one_ulp_float(chain):
    def f(o):
        p = o["data"]["content"]["payload"]["parameters"]
        p["beta"] = float.fromhex(p["beta"].hex()[:-1] + format(int(p["beta"].hex()[-1], 16) ^ 1, "x"))
    with pytest.raises(tv.Invalid, match="CID mismatch"):
        tv.check_pulse(tampered(f, k=0), *chain)


def test_tamper_recomputed_cid_fails_signature(chain):
    obj = tampered(lambda o: o["data"]["content"]["payload"].__setitem__("timestamp", "2023-10-27T00:00:00.000Z"))
    obj["cid"] = {"/": str(tv.cid_v1_dag_cbor(tv.dag_cbor(tv.from_dag_json(obj["data"]))))}
    with pytest.raises(tv.Invalid, match="payload is not the multihash"):
        tv.check_pulse(obj, *chain)


def test_tamper_signature(chain):
    def f(o):
        h, p, s = o["data"]["signature"].split(".")
        sig = bytearray(tv.b64url(s))
        sig[-1] ^= 1
        o["data"]["signature"] = ".".join([h, p, base64.urlsafe_b64encode(sig).decode().rstrip("=")])
    obj = tampered(f)
    obj["cid"] = {"/": str(tv.cid_v1_dag_cbor(tv.dag_cbor(tv.from_dag_json(obj["data"]))))}
    with pytest.raises(tv.Invalid, match="bad signature"):
        tv.check_pulse(obj, *chain)


def test_wrong_key_or_chain(chain):
    cid, key = chain
    other = dict(key, n=base64.urlsafe_b64encode(bytes([0xC1]) + bytes(255)).decode().rstrip("="))
    with pytest.raises(tv.Invalid, match="bad signature"):
        tv.check_pulse(load("pulse5.json"), cid, other)
    with pytest.raises(tv.Invalid, match="not on chain"):
        tv.check_pulse(load("pulse5.json"), tv.CID.parse(str(tv.from_dag_json(load("pulse0.json")["cid"]))), key)
    with pytest.raises(tv.Invalid, match="expected"):
        tv.check_chain_record(load("chain.json"), "bafyriq" + "a" * 100)


def test_rejects_extra_fields_and_other_alg(chain):
    obj = tampered(lambda o: o.__setitem__("extra", 1))
    with pytest.raises(tv.Invalid):
        tv.check_pulse(obj, *chain)
    obj = tampered(lambda o: o["data"].__setitem__(
        "signature", "eyJhbGciOiJub25lIn0" + o["data"]["signature"][o["data"]["signature"].index("."):]))
    obj["cid"] = {"/": str(tv.cid_v1_dag_cbor(tv.dag_cbor(tv.from_dag_json(obj["data"]))))}
    with pytest.raises(tv.Invalid, match="alg"):
        tv.check_pulse(obj, *chain)


# ---- DAG-CBOR against the spec ----
@pytest.mark.parametrize("value,hexed", [
    (0, "00"), (23, "17"), (24, "1818"), (255, "18ff"), (256, "190100"), (65536, "1a00010000"),
    (2 ** 32, "1b0000000100000000"), (-1, "20"), (-25, "3818"), (1.5, "fb3ff8000000000000"),
    (1.0, "fb3ff0000000000000"), (True, "f5"), (False, "f4"), (None, "f6"), ("a", "6161"), (b"\x01", "4101"),
    ([1, [2]], "820181 02".replace(" ", "")), ({"bb": 1, "a": 2, "c": 3}, "a3616102616303626262 01".replace(" ", "")),
])
def test_dag_cbor_vectors(value, hexed):
    assert tv.dag_cbor(value).hex() == hexed


def test_dag_cbor_rejects_nan():
    with pytest.raises(tv.Invalid):
        tv.dag_cbor(float("nan"))


def test_cid_roundtrip():
    s = cc.CHAIN_CID
    assert str(tv.CID.parse(s)) == s
    raw = tv.CID.parse(s).raw
    assert raw[:4] == bytes([0x01, 0x71, 0x14, 0x40]) and len(raw) == 68


# ---- synthetic chains, signed with a throwaway test key ----
def _is_prime(n, rng):
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(24):
        x = pow(rng.randrange(2, n - 1), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits, rng):
    while True:
        c = rng.getrandbits(bits) | (3 << (bits - 2)) | 1
        if _is_prime(c, rng):
            return c


def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class FakeChain:
    """A Twine-shaped chain built here, with a throwaway 1024-bit key."""

    def __init__(self, seed=1):
        rng = random.Random(seed)
        while True:
            p, q = _prime(512, rng), _prime(512, rng)
            n, e = p * q, 65537
            phi = (p - 1) * (q - 1)
            if p != q and phi % e:
                break
        self.n, self.d = n, pow(e, -1, phi)
        k = (n.bit_length() + 7) // 8
        self.jwk = {"alg": "RS256", "e": "AQAB", "kty": "RSA", "n": b64u(n.to_bytes(k, "big"))}
        self.record = self.sign({"key": self.jwk, "meta": {"name": "test"}, "specification": "twine/1.0.x"})
        self.cid = str(tv.from_dag_json(self.record["cid"]))
        self.pulses = []

    def sign(self, content_json):
        content = tv.from_dag_json(content_json)
        h = b64u(b'{"alg":"RS256"}')
        pl = b64u(tv.multihash_sha3_512(tv.dag_cbor(content)))
        k = (self.n.bit_length() + 7) // 8
        t = tv.SHA256_PREFIX + hashlib.sha256(f"{h}.{pl}".encode()).digest()
        em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        sig = pow(int.from_bytes(em, "big"), self.d, self.n).to_bytes(k, "big")
        data_json = {"content": content_json, "signature": f"{h}.{pl}.{b64u(sig)}"}
        cid = tv.cid_v1_dag_cbor(tv.dag_cbor(tv.from_dag_json(data_json)))
        return {"cid": {"/": str(cid)}, "data": data_json}

    def add(self, stage, rnd, ts, randomness=None, n_bits=512):
        payload = {"round": rnd, "stage": stage, "timestamp": ts}
        if stage == "request":
            payload["parameters"] = {"nBitsOut": n_bits, "isQuantum": False, "beta": 0.0123}
        if stage == "randomness":
            payload["randomness"] = {"/": {"bytes": base64.b64encode(randomness).decode().rstrip("=")}}
        i = len(self.pulses)
        links = [self.pulses[-1]["cid"]] if self.pulses else []
        self.pulses.append(self.sign({"chain": {"/": self.cid}, "index": i, "links": links, "mixins": [],
                                      "payload": payload, "source": ""}))
        return self

    def round(self, rnd, t_req, t_pre, t_rand, randomness=None, n_bits=512):
        if randomness is None:
            randomness = hashlib.sha512(str(rnd).encode()).digest()
        return (self.add("request", rnd, t_req, n_bits=n_bits).add("precommit", rnd, t_pre)
                .add("randomness", rnd, t_rand, randomness))

    def by_index(self):
        return {p["data"]["content"]["index"]: p for p in self.pulses}

    def runs(self):
        return cc.build_runs(self.record, self.by_index(), expected_chain=self.cid)

    def write(self, tmp_path, runs=None):
        out = tmp_path / "runs.json"
        cc.dump_runs(str(out), self.record, self.runs() if runs is None else runs, "2026-12-16T00:00:00Z")
        return out

    def check(self, path):
        return cc.check_runs_file(str(path), quiet=True, expected_chain=self.cid)


def idx(run):
    return [p["data"]["content"]["index"] for p in run[1]]


@pytest.fixture(scope="module")
def three_days():
    c = FakeChain()
    c.round(0, "2024-01-01T10:00:00.000Z", "2024-01-01T10:01:00.000Z", "2024-01-01T10:02:00.000Z",
            randomness=b"\x00" + bytes(range(1, 64)))                       # 64 bytes, first byte zero
    c.round(1, "2024-01-01T20:00:00.000Z", "2024-01-01T20:01:00.000Z", "2024-01-01T20:02:00.000Z")
    c.round(2, "2024-01-01T23:59:00.000Z", "2024-01-02T00:00:30.000Z", "2024-01-02T00:01:00.000Z")  # spans midnight
    c.round(3, "2024-01-02T05:00:00.000Z", "2024-01-02T05:01:00.000Z", "2024-01-02T05:02:00.000Z")
    c.round(4, "2024-01-04T08:00:00.000Z", "2024-01-04T08:01:00.000Z", "2024-01-04T08:02:00.000Z")  # 3 Jan empty
    return c


def test_synthetic_runs(three_days, tmp_path):
    runs = three_days.runs()
    assert [(d, idx((d, ps))) for d, ps, _ in runs] == [
        ("2024-01-01", [0, 1, 2]), ("2024-01-02", [6, 7, 8]), ("2024-01-04", [11, 12, 13, 14])]
    assert [rq["data"]["content"]["index"] for *_, rq in runs] == [0, 6, 12]
    headers = three_days.check(three_days.write(tmp_path))
    assert headers["2024-01-01"] == "0001"                                   # zero byte kept or restored
    assert headers["2024-01-02"] == hashlib.sha512(b"2").hexdigest()[:4]
    assert headers["2024-01-04"] == hashlib.sha512(b"4").hexdigest()[:4]


def test_leading_zero_restored(tmp_path):
    c = FakeChain(seed=2)
    c.round(0, "2024-01-01T10:00:00Z", "2024-01-01T10:01:00Z", "2024-01-01T10:02:00Z", randomness=b"\x7f" * 62)
    assert c.check(c.write(tmp_path)) == {"2024-01-01": "0000"}


def test_short_output_without_512_bits_refused(tmp_path):
    c = FakeChain(seed=3)
    c.round(0, "2024-01-01T10:00:00Z", "2024-01-01T10:01:00Z", "2024-01-01T10:02:00Z", randomness=b"\x01" * 32,
            n_bits=256)
    with pytest.raises(tv.Invalid, match="not covered"):
        c.check(c.write(tmp_path))


def test_index_zero_dated_before_day(tmp_path):
    c = FakeChain(seed=4)
    c.add("request", 0, "2024-01-01T23:59:59.900Z").add("precommit", 0, "2024-01-02T00:00:01Z")
    c.add("randomness", 0, "2024-01-02T00:00:02Z", bytes(64))
    runs = c.runs()
    assert [(d, idx((d, ps))) for d, ps, _ in runs] == [("2024-01-02", [0, 1, 2])]
    assert c.check(c.write(tmp_path)) == {"2024-01-02": "0000"}


def doc_with(three_days, tmp_path, edit):
    path = three_days.write(tmp_path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    edit(doc)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


@pytest.mark.parametrize("edit,match", [
    (lambda d: d["days"][1]["pulses"].pop(0), "last pulse dated before"),           # run starts on the day
    (lambda d: d["days"][2]["pulses"].pop(1), "not consecutive"),                    # gap in the run
    (lambda d: d["days"][2]["pulses"].pop(), "first randomness"),                    # stops before the header
    (lambda d: d["days"][1]["pulses"].reverse(), "last pulse dated before"),
    (lambda d: d["days"][1].__setitem__("day", "2024-01-03"), "not dated on the day"),
    (lambda d: d["days"][2].__setitem__("request", d["days"][1]["request"]), "header's round"),
    (lambda d: d["days"].append(d["days"][0]), "two runs"),
    (lambda d: d["days"][0].__setitem__("extra", 1), "unexpected fields"),
    (lambda d: d.__setitem__("format", "other"), "not a CURBy-Q runs file"),
])
def test_tampered_runs_file(three_days, tmp_path, edit, match):
    with pytest.raises(tv.Invalid, match=match):
        three_days.check(doc_with(three_days, tmp_path, edit))


def test_run_extended_past_header_refused(three_days, tmp_path):
    def edit(d):
        d["days"][0]["pulses"] += three_days.pulses[3:6]                        # second randomness on the day
    with pytest.raises(tv.Invalid, match="first randomness"):
        three_days.check(doc_with(three_days, tmp_path, edit))


def test_run_from_foreign_chain_refused(three_days, tmp_path):
    other = FakeChain(seed=5)
    other.round(0, "2024-01-01T10:00:00Z", "2024-01-01T10:01:00Z", "2024-01-01T10:02:00Z")
    with pytest.raises(tv.Invalid):
        three_days.check(doc_with(three_days, tmp_path,
                                  lambda d: d["days"].__setitem__(0, {"day": "2024-01-01", "pulses": other.pulses,
                                                                      "request": other.pulses[0]})))


def test_build_refuses_broken_chain(three_days):
    pulses = three_days.by_index()
    gap = {k: v for k, v in pulses.items() if k != 5}
    with pytest.raises(tv.Invalid, match="missing"):
        cc.build_runs(three_days.record, gap, expected_chain=three_days.cid)
    def resigned(i, **change):                                 # validly signed, but breaks the chain
        c = copy.deepcopy(pulses[i]["data"]["content"])
        c.update({k: v for k, v in change.items() if k != "timestamp"})
        if "timestamp" in change:
            c["payload"]["timestamp"] = change["timestamp"]
        out = dict(pulses)
        out[i] = three_days.sign(c)
        return out
    with pytest.raises(tv.Invalid, match="links\\[0\\] is not the CID of pulse 4"):
        cc.build_runs(three_days.record, resigned(5, links=[pulses[3]["cid"]]), expected_chain=three_days.cid)
    with pytest.raises(tv.Invalid, match="backwards"):
        cc.build_runs(three_days.record, resigned(5, timestamp="2024-01-01T19:00:00.000Z"),
                      expected_chain=three_days.cid)
    with pytest.raises(tv.Invalid, match="two different pulses"):
        cc.build_runs(three_days.record, lambda: iter(list(pulses.values()) + [resigned(5, mixins=[1])[5]]),
                      expected_chain=three_days.cid)


# ---- fetch, against a local stand-in for the API ----
def test_fetch_resumes_and_fills_gaps(three_days, tmp_path):
    c = three_days
    rounds = {r: [p for p in c.pulses if p["data"]["content"]["payload"]["round"] == r] for r in range(5)}
    rounds[3] = rounds[3][:2]                                   # a round that omits a pulse: filled one by one
    hits = []

    class API(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits.append(self.path)
            parts = self.path.strip("/").split("/")
            body = None
            if parts[:2] == ["curbyq", "round"]:
                body = rounds[4] if parts[2] == "latest" else rounds.get(int(parts[2]))
            elif parts[:2] == ["chains", c.cid] and len(parts) == 2:
                body = c.record
            elif parts[:2] == ["chains", c.cid] and parts[2] == "pulses":
                body = c.pulses[int(parts[3])]
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), API)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    raw = str(tmp_path / "raw")
    try:
        cc.main(["fetch", "--raw", raw, "--base-url", base, "--chain", c.cid, "--last", "2", "--workers", "2"])
        with open(tmp_path / "raw" / "rounds.jsonl", "a", encoding="utf-8") as f:
            f.write('{"round":3,"body":"[{\\"ci')                  # as if stopped mid-write
        n_first = len(hits)
        cc.main(["fetch", "--raw", raw, "--base-url", base, "--chain", c.cid, "--workers", "2"])
    finally:
        srv.shutdown()
    later = hits[n_first:]
    assert not any(h.endswith(("/round/0", "/round/1", "/round/2")) for h in later)     # resumed
    assert f"/chains/{c.cid}/pulses/11" in later                                        # gap filled
    out = str(tmp_path / "runs.json")
    cc.main(["runs", "--raw", raw, "--out", out, "--chain", c.cid])
    assert cc.check_runs_file(out, quiet=True, expected_chain=c.cid) == c.check(c.write(tmp_path))


def test_compare_with_run2(three_days, tmp_path, capsys):
    path = three_days.write(tmp_path)
    headers = three_days.check(path)
    runs = three_days.runs()
    run2 = tmp_path / "curbyq.jsonl"

    def write(rows):
        run2.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    rows = []
    for d, ps, _ in runs:
        c = ps[-1]["data"]["content"]
        out = tv.from_dag_json(c["payload"]["randomness"])
        rows.append({"source": "CURBy-Q", "round": c["payload"]["round"], "pulseIndex": c["index"],
                     "timeStamp": c["payload"]["timestamp"], "outputValue": (bytes(64 - len(out)) + out).hex()})
    later = dict(rows[0], pulseIndex=5, timeStamp="2024-01-01T20:02:00.000Z", outputValue="ffff" + "0" * 124)
    write(rows + [later])                                       # a later round on the same day does not count
    assert cc.compare_run2(str(path), headers, str(run2))
    write(rows[:2] + [dict(rows[2], outputValue="abcd" + rows[2]["outputValue"][4:])])
    assert not cc.compare_run2(str(path), headers, str(run2))
    write(rows[:2])
    assert not cc.compare_run2(str(path), headers, str(run2))
