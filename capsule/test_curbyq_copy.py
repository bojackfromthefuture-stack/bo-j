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
import signal
import subprocess
import sys
import threading
import time

import pytest

import copy_curbyq as cc
import twine_verify as tv

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE / "testdata" / "curbyq"
SAMPLE_SHA256 = {  # the six files as fetched from api.entwine.me on 2026-12-15
    "chain.json": "d6d9c957a446240be9184ce4e6af8c7b916f0ab289896693cada2b583af984ce",
    "pulse0.json": "4f8035cb66640937af7ecd565976b038f6b948de6f72946bfa34f2cb6723b237",
    "pulse5.json": "11ac0f43038caac8bc8283c5ea2319a7baef6521aefa5ad138177e2bd4fad093",
    "round0.json": "098618a2e5b9f283236e52c744d942df9943e3d59ebe5d79d92b1de0b787cae0",
    "round1.json": "d8a23b24b2ebc8bb725180cda725953ef12d1ac08b9997d239f2d73f8dfc0207",
    "round_latest.json": "b70ec1f7c6db0bcf09308340d14052f40ad1ce119803281d6c8f8563dd088d58",
}


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def chain():
    return tv.check_chain_record(load("chain.json"), cc.CHAIN_CID)


# ---- real pulses ----
def test_samples_unchanged():
    for name, digest in SAMPLE_SHA256.items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == digest, name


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
    assert [(d, [p["data"]["content"]["index"] for p in ps]) for d, ps, *_ in runs] == [("2023-10-26", [0, 1, 2])]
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
    assert [(d, idx((d, ps))) for d, ps, *_ in runs] == [
        ("2024-01-01", [0, 1, 2]), ("2024-01-02", [6, 7, 8]), ("2024-01-04", [11, 12, 13, 14])]
    assert [rq["data"]["content"]["index"] for _, _, rq, _ in runs] == [0, 6, 12]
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
    assert [(d, idx((d, ps))) for d, ps, *_ in runs] == [("2024-01-02", [0, 1, 2])]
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
class StandIn:
    """A local stand-in for api.entwine.me serving a FakeChain. `hook(path)` may return (status, body, headers)
    to override an answer; every request is logged with its time."""

    def __init__(self, chain, hook=None, delay=0.0):
        self.chain, self.hook, self.delay, self.hits = chain, hook, delay, []
        rounds = {}
        for p in chain.pulses:
            rounds.setdefault(p["data"]["content"]["payload"]["round"], []).append(p)
        self.rounds = rounds
        stand_in = self

        class API(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                stand_in.hits.append((time.monotonic(), self.path))
                if stand_in.delay:
                    time.sleep(stand_in.delay)
                status, body, headers = stand_in.answer(self.path)
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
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
        c, parts = self.chain, path.strip("/").split("/")
        if parts[:2] == ["curbyq", "round"]:
            n = max(self.rounds) if parts[2] == "latest" else int(parts[2])
            if n in self.rounds:
                return 200, self.rounds[n], {}
        elif parts[:2] == ["chains", c.cid] and len(parts) == 2:
            return 200, c.record, {}
        elif parts[:2] == ["chains", c.cid] and parts[2] == "pulses" and int(parts[3]) < len(c.pulses):
            return 200, c.pulses[int(parts[3])], {}
        return 404, b"not found", {}

    def paths(self):
        return [p for _, p in self.hits]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def fast_retries(monkeypatch):
    monkeypatch.setattr(cc, "RETRY_DELAY", 0.001)


def fetch(api, raw, *extra):
    cc.main(["fetch", "--raw", str(raw), "--base-url", api.url, "--chain", api.chain.cid, "--workers", "2", *extra])


def test_fetch_resumes_and_fills_gaps(three_days, tmp_path):
    c = three_days
    api = StandIn(c)
    api.rounds[3] = api.rounds[3][:2]                           # a round that omits a pulse: filled one by one
    raw = tmp_path / "raw"
    try:
        fetch(api, raw, "--last", "2")
        with open(raw / "rounds.jsonl", "a", encoding="utf-8") as f:
            f.write('{"round":3,"body":"[{\\"ci')                  # as if stopped mid-write
        n_first = len(api.hits)
        fetch(api, raw)
    finally:
        api.close()
    later = api.paths()[n_first:]
    assert not any(h.endswith(("/round/0", "/round/1", "/round/2")) for h in later)     # resumed
    assert f"/chains/{c.cid}/pulses/11" in later                                        # gap filled
    out = str(tmp_path / "runs.json")
    cc.main(["runs", "--raw", str(raw), "--out", out, "--chain", c.cid])
    assert cc.check_runs_file(out, quiet=True, expected_chain=c.cid) == c.check(c.write(tmp_path))


@pytest.mark.parametrize("answer", [(404, b"not found", {}), (200, [], {})])
def test_fetch_newest_round_lost_once_is_recovered(three_days, tmp_path, fast_retries, answer):
    """M2: a 404 or [] on the newest round, once, must not shorten the copy."""
    told = []

    def hook(path):
        if path == "/curbyq/round/4" and not told:
            told.append(path)
            return answer
    api = StandIn(three_days, hook)
    raw = tmp_path / "raw"
    try:
        fetch(api, raw)
    finally:
        api.close()
    have = {p["data"]["content"]["index"] for p in cc.iter_pulses(str(raw))}
    assert have == set(range(15))                                # pulses 12-14 fetched one by one
    out = str(tmp_path / "runs.json")
    cc.main(["runs", "--raw", str(raw), "--out", out, "--chain", three_days.cid])
    assert sorted(cc.check_runs_file(out, quiet=True, expected_chain=three_days.cid)) == \
        ["2024-01-01", "2024-01-02", "2024-01-04"]
    assert 4 not in cc.saved_rounds(str(raw / "rounds.jsonl"))   # the empty round is asked for again next time


def test_fetch_end_of_chain_never_lowered(three_days, tmp_path, fast_retries):
    raw = tmp_path / "raw"
    api = StandIn(three_days)
    try:
        fetch(api, raw)
    finally:
        api.close()
    shorter = StandIn(three_days, lambda p: (200, api.rounds[2], {}) if p.endswith("/latest") else
                      (404, b"gone", {}) if p in ("/curbyq/round/4", f"/chains/{three_days.cid}/pulses/14") else None)
    try:
        (raw / "pulses.jsonl").unlink(missing_ok=True)
        lines = (raw / "rounds.jsonl").read_text(encoding="utf-8").splitlines(keepends=True)
        (raw / "rounds.jsonl").write_text("".join(l for l in lines if '"round":4' not in l), encoding="utf-8")
        with pytest.raises(SystemExit, match="still missing"):
            fetch(shorter, raw)                                  # the API now claims round 2 is the latest
    finally:
        shorter.close()
    assert tv.loads((raw / "latest.json").read_text(encoding="utf-8"))["top"] == 14


def test_fetch_no_latest_round(three_days, tmp_path, fast_retries):
    api = StandIn(three_days, lambda p: (200, [], {}) if p.endswith("/latest") else None)
    try:
        with pytest.raises(SystemExit, match="no latest round"):
            fetch(api, tmp_path / "raw")
    finally:
        api.close()


def test_fetch_bad_body_is_a_failed_round(three_days, tmp_path, fast_retries):
    """M1: an HTML page served as round 1 fails that round only; a rerun completes."""
    api = StandIn(three_days, lambda p: (200, b"<html>maintenance</html>", {}) if p == "/curbyq/round/1" else None)
    raw = tmp_path / "raw"
    try:
        with pytest.raises(SystemExit, match="1 rounds could not be fetched"):
            fetch(api, raw)
        assert {f"/curbyq/round/{n}" for n in (0, 2, 3, 4)} <= set(api.paths())
        api.hook = None
        fetch(api, raw)
    finally:
        api.close()
    assert {p["data"]["content"]["index"] for p in cc.iter_pulses(str(raw))} == set(range(15))


def test_fetch_wrong_round_in_answer(three_days, tmp_path, fast_retries):
    api = StandIn(three_days, lambda p: (200, api.rounds[0], {}) if p == "/curbyq/round/2" else None)
    try:
        with pytest.raises(SystemExit, match="could not be fetched"):
            fetch(api, tmp_path / "raw")
    finally:
        api.close()
    saved = (tmp_path / "raw" / "rounds.jsonl").read_text(encoding="utf-8")
    assert '"round":2' not in saved


def test_fetch_stops_when_the_api_is_down(tmp_path, fast_retries):
    """M1: after 20 failed rounds in a row nothing more is asked."""
    c = FakeChain(seed=6)
    for r in range(100):
        c.round(r, "2024-01-01T10:00:00Z", "2024-01-01T10:00:01Z", "2024-01-01T10:00:02Z")
    api = StandIn(c, lambda p: (500, b"down", {}) if "/round/" in p and not p.endswith("/latest") else None)
    try:
        with pytest.raises(SystemExit, match="in a row"):
            fetch(api, tmp_path / "raw")
        time.sleep(0.3)
        rounds_asked = {p for p in api.paths() if "/round/" in p and not p.endswith("/latest")}
    finally:
        api.close()
    assert len(rounds_asked) <= cc.MAX_CONSECUTIVE_FAILED + 4     # + the two workers' queue


def test_fetch_honours_retry_after(three_days, tmp_path, fast_retries):
    told = []

    def hook(path):
        if path == "/curbyq/round/1" and not told:
            told.append(1)
            return 429, b"slow down", {"Retry-After": "1"}
    api = StandIn(three_days, hook)
    try:
        fetch(api, tmp_path / "raw")
    finally:
        api.close()
    times = [t for t, p in api.hits if p == "/curbyq/round/1"]
    assert len(times) == 2 and times[1] - times[0] >= 0.95


@pytest.mark.skipif(sys.platform == "win32", reason="sends SIGINT")
def test_fetch_stops_at_ctrl_c(tmp_path):
    """M1: after Ctrl-C the stand-in stops receiving requests almost at once."""
    c = FakeChain(seed=7)
    for r in range(600):
        c.round(r, "2024-01-01T10:00:00Z", "2024-01-01T10:00:01Z", "2024-01-01T10:00:02Z")
    api = StandIn(c, delay=0.01)
    try:
        proc = subprocess.Popen([sys.executable, str(HERE / "copy_curbyq.py"), "fetch", "--raw", str(tmp_path / "raw"),
                                 "--base-url", api.url, "--chain", c.cid, "--workers", "4"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.monotonic() + 30
        while len(api.hits) < 40 and time.monotonic() < deadline:
            time.sleep(0.02)
        proc.send_signal(signal.SIGINT)
        t_int, n_int = time.monotonic(), len(api.hits)
        out, _ = proc.communicate(timeout=30)
        t_end = time.monotonic()
    finally:
        api.close()
    assert proc.returncode != 0 and "Ctrl-C" in out
    assert len(api.hits) - n_int <= 8                                # at most the queued few
    assert t_end - t_int < 5
    saved = cc.saved_rounds(str(tmp_path / "raw" / "rounds.jsonl"))
    assert 0 < len(saved) < 600


def test_compare_with_run2(three_days, tmp_path, capsys):
    path = three_days.write(tmp_path)
    headers = three_days.check(path)
    runs = three_days.runs()
    run2 = tmp_path / "curbyq.jsonl"

    def write(rows):
        run2.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    rows = []
    for d, ps, *_ in runs:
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


# ---- audit of f7d2cf1: L1-L7 ----
def resign_cid(obj):
    obj["cid"] = {"/": str(tv.cid_v1_dag_cbor(tv.dag_cbor(tv.from_dag_json(obj["data"]))))}
    return obj


def test_signature_plus_n_refused(chain):
    """L1: s + n verifies under pow(s, e, n) but is not a valid signature (RFC 8017; twine-core rejects it)."""
    cid, key = chain
    n = int.from_bytes(tv.b64url(key["n"]), "big")
    k = (n.bit_length() + 7) // 8
    for obj in load("round0.json") + load("round1.json"):
        h, p, sig = obj["data"]["signature"].split(".")
        s2 = int.from_bytes(tv.b64url(sig), "big") + n
        if s2.bit_length() <= 8 * k:
            break
    else:
        pytest.skip("no sample signature leaves room for s + n")
    bad = copy.deepcopy(obj)
    bad["data"]["signature"] = ".".join([h, p, b64u(s2.to_bytes(k, "big"))])
    with pytest.raises(tv.Invalid, match="bad signature"):
        tv.check_pulse(resign_cid(bad), cid, key)


@pytest.mark.parametrize("spell", [lambda s: s + "=", lambda s: s.replace("-", "+").replace("_", "/"),
                                   lambda s: s[:10] + " " + s[10:], lambda s: s + "A"])
def test_signature_spelling_variants_refused(chain, spell):
    obj = copy.deepcopy(load("round1.json")[2])
    h, p, sig = obj["data"]["signature"].split(".")
    variant = spell(sig)
    if variant == sig:
        pytest.skip("this signature has no character to respell")
    obj["data"]["signature"] = ".".join([h, p, variant])
    with pytest.raises(tv.Invalid):
        tv.check_pulse(resign_cid(obj), *chain)


def real_runs_file(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "chain.json").write_text((DATA / "chain.json").read_text(encoding="utf-8"), encoding="utf-8")
    with open(raw / "rounds.jsonl", "w", encoding="utf-8") as f:
        for n, name in [(0, "round0.json"), (1, "round1.json")]:
            f.write(json.dumps({"round": n, "body": (DATA / name).read_text(encoding="utf-8")}) + "\n")
    out = tmp_path / "runs.json"
    cc.main(["runs", "--raw", str(raw), "--out", str(out)])
    return out


def test_duplicate_keys_and_nan_refused(tmp_path):
    """L2: a file that two JSON readers could read differently is refused."""
    path = real_runs_file(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert text.count('{"day":"2023-10-26"') == 1
    path.write_text(text.replace('{"day":"2023-10-26"', '{"day":"2023-10-27","day":"2023-10-26"'), encoding="utf-8")
    with pytest.raises(tv.Invalid, match="duplicate JSON key"):
        cc.check_runs_file(str(path))
    path.write_text(text.replace('"made_utc":', '"x":NaN,"made_utc":'), encoding="utf-8")
    with pytest.raises(tv.Invalid, match="non-JSON constant"):
        cc.check_runs_file(str(path))


@pytest.mark.parametrize("pick,match", [
    (lambda c: c.pulses[7], "not the header's round's"),                        # precommit as request
    (lambda c: c.pulses[8], "not the header's round's"),                        # the header itself
    (lambda c: c.pulses[9], "not the header's round's"),                        # next round's request
])
def test_wrong_request_refused(three_days, tmp_path, pick, match):
    with pytest.raises(tv.Invalid, match=match):
        three_days.check(doc_with(three_days, tmp_path, lambda d: d["days"][1].__setitem__("request",
                                                                                           pick(three_days))))


def test_request_from_another_chain_refused(three_days, tmp_path):
    other = FakeChain(seed=8)
    other.round(2, "2024-01-01T23:59:00Z", "2024-01-02T00:00:30Z", "2024-01-02T00:01:00Z")
    with pytest.raises(tv.Invalid):
        three_days.check(doc_with(three_days, tmp_path, lambda d: d["days"][1].__setitem__("request",
                                                                                           other.pulses[0])))


def test_reused_round_number(tmp_path):
    """L3: a chain that reuses a round number is refused by runs, and a hand-made file pairing a header with the
    other request of that number is refused by verify."""
    c = FakeChain(seed=9)
    c.round(0, "2024-01-01T10:00:00Z", "2024-01-01T10:01:00Z", "2024-01-01T10:02:00Z")
    c.round(0, "2024-01-02T10:00:00Z", "2024-01-02T10:01:00Z", "2024-01-02T10:02:00Z", randomness=b"\x7f" * 63,
            n_bits=256)
    with pytest.raises(tv.Invalid, match="two request pulses for round 0"):
        c.runs()
    runs = [("2024-01-01", c.pulses[0:3], c.pulses[0], []), ("2024-01-02", c.pulses[2:6], c.pulses[0], [c.pulses[1]])]
    with pytest.raises(tv.Invalid, match="another request pulse of round 0"):
        c.check(c.write(tmp_path, runs))
    runs[1] = ("2024-01-02", c.pulses[2:6], c.pulses[0], [])
    with pytest.raises(tv.Invalid, match="does not link"):
        c.check(c.write(tmp_path, runs))
    runs[1] = ("2024-01-02", c.pulses[2:6], c.pulses[3], [])                # its own request: 256 bits, 63 bytes
    with pytest.raises(tv.Invalid, match="not covered"):
        c.check(c.write(tmp_path, runs))


def test_day_with_pulses_but_no_randomness(tmp_path):
    c = FakeChain(seed=10)
    c.round(0, "2024-01-01T10:00:00Z", "2024-01-01T10:01:00Z", "2024-01-01T10:02:00Z")
    c.add("request", 1, "2024-01-02T10:00:00Z").add("precommit", 1, "2024-01-02T10:01:00Z")   # round 1 stops
    c.round(2, "2024-01-03T10:00:00Z", "2024-01-03T10:01:00Z", "2024-01-03T10:02:00Z")
    runs = c.runs()
    assert [(d, idx((d, ps))) for d, ps, *_ in runs] == [("2024-01-01", [0, 1, 2]), ("2024-01-03", [4, 5, 6, 7])]
    assert sorted(c.check(c.write(tmp_path))) == ["2024-01-01", "2024-01-03"]


def test_second_pass_swap_refused(three_days):
    """L6: a validly signed fork met only in the second pass is refused."""
    pulses = three_days.by_index()
    fork = copy.deepcopy(pulses[8]["data"]["content"])
    fork["payload"]["randomness"] = {"/": {"bytes": base64.b64encode(b"\xff" * 64).decode().rstrip("=")}}
    fork = three_days.sign(fork)
    calls = []

    def iterate():
        calls.append(1)
        return iter([fork if (len(calls) == 2 and i == 8) else p for i, p in sorted(pulses.items())])
    with pytest.raises(tv.Invalid, match="changed between the two passes"):
        cc.build_runs(three_days.record, iterate, expected_chain=three_days.cid)


def test_compare_run2_expects_the_round_0_difference(tmp_path, capsys):
    """L4: run 2 started at round 1 (CURBY_NOTE_v1_B.txt), so 2023-10-26 differs as recorded there, and only so."""
    path = real_runs_file(tmp_path)
    headers = cc.check_runs_file(str(path), quiet=True)
    c = load("round1.json")[2]["data"]["content"]
    row = {"source": "CURBy-Q", "round": 1, "pulseIndex": 5, "timeStamp": c["payload"]["timestamp"],
           "outputValue": tv.from_dag_json(c["payload"]["randomness"]).hex()}
    assert row["outputValue"][:4] == "3cce"
    run2 = tmp_path / "curbyq.jsonl"
    run2.write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert cc.compare_run2(str(path), headers, str(run2))
    assert "expected (CURBY_NOTE_v1_B.txt)" in capsys.readouterr().out
    run2.write_text(json.dumps(dict(row, pulseIndex=4)) + "\n", encoding="utf-8")
    assert not cc.compare_run2(str(path), headers, str(run2))


@pytest.mark.parametrize("edit", [
    lambda d: d["days"][0].__setitem__("pulses", 7),
    lambda d: d["days"][0]["pulses"].__setitem__(0, 7),
    lambda d: d["days"][0].__setitem__("request", "x"),
    lambda d: d.__setitem__("days", {}),
    lambda d: d["days"].__setitem__(0, []),
    lambda d: d["days"][0].__setitem__("day", 20240101),
])
def test_cli_malformed_says_invalid(three_days, tmp_path, edit):
    """L5: malformed input ends in "INVALID: ...", not a traceback."""
    cc.main(["verify", str(three_days.write(tmp_path)), "--chain", three_days.cid])       # the intact file passes
    path = doc_with(three_days, tmp_path, edit)
    with pytest.raises(SystemExit) as e:
        cc.main(["verify", str(path), "--chain", three_days.cid])
    assert str(e.value.code).startswith("INVALID") and "chain record is" not in str(e.value.code)


@pytest.mark.parametrize("ts", ["2024-01-01T00:00:00Z\n", "\uff12\uff10\uff12\uff14-01-01T00:00:00Z",
                                "2024-01-01T00:00:00.1234567Z", "2024-01-01T00:00:00+00:00",
                                "2024-02-30T00:00:00Z"])
def test_timestamp_strict(ts):
    with pytest.raises(tv.Invalid, match="unexpected timestamp"):
        cc.when({"data": {"content": {"payload": {"timestamp": ts}}}})


def straddling_chain(seed, reuse):
    """Day 2's round starts on day 1 (request 23:58, precommit 23:59), so its request lies before the run."""
    c = FakeChain(seed=seed)
    c.round(0, "2024-01-01T10:00:00Z", "2024-01-01T10:01:00Z", "2024-01-01T10:02:00Z")
    c.round(0 if reuse else 1, "2024-01-01T23:58:00Z", "2024-01-01T23:59:00Z", "2024-01-02T00:01:00Z",
            randomness=b"\x7f" * 63, n_bits=256 if reuse else 512)
    return c


def test_request_before_the_run(tmp_path):
    c = straddling_chain(11, reuse=False)
    runs = c.runs()
    assert [(d, idx((d, ps)), rq["data"]["content"]["index"], len(ld)) for d, ps, rq, ld in runs] == \
        [("2024-01-01", [0, 1, 2], 0, 0), ("2024-01-02", [4, 5], 3, 0)]
    assert c.check(c.write(tmp_path)) == {"2024-01-01": hashlib.sha512(b"0").hexdigest()[:4], "2024-01-02": "007f"}
    bad = [runs[0], ("2024-01-02", runs[1][1], c.pulses[0], [c.pulses[1], c.pulses[2], c.pulses[3]])]
    with pytest.raises(tv.Invalid, match="request pulse is not the header's round's"):
        c.check(c.write(tmp_path, bad))


def test_reused_round_request_before_the_run_refused(tmp_path):
    """The residual of L3 (re-review of f8b4a7f): a reused round number whose second request lies before the run.
    The first request can be named only with a lead through the second, which is refused."""
    c = straddling_chain(12, reuse=True)
    with pytest.raises(tv.Invalid, match="two request pulses"):
        c.runs()
    day2 = c.pulses[4:6]
    for lead, match in [([c.pulses[1], c.pulses[2], c.pulses[3]], "another request pulse of round 0"),
                        ([], "does not link"), ([c.pulses[1], c.pulses[2]], "does not link")]:
        with pytest.raises(tv.Invalid, match=match):
            c.check(c.write(tmp_path, [("2024-01-02", day2, c.pulses[0], lead)]))
    with pytest.raises(tv.Invalid, match="not covered"):              # its own request: 256 bits, 63 bytes
        c.check(c.write(tmp_path, [("2024-01-02", day2, c.pulses[3], [])]))


def test_lead_when_the_request_is_in_the_run_refused(three_days, tmp_path):
    with pytest.raises(tv.Invalid, match="a lead is given"):
        three_days.check(doc_with(three_days, tmp_path,
                                  lambda d: d["days"][1].__setitem__("lead", [three_days.pulses[5]])))


def test_fetch_implausible_latest_refused(three_days, tmp_path, fast_retries):
    """N2: a latest answer far beyond its round is refused, and never stored."""
    bogus = copy.deepcopy(three_days.pulses[12])
    bogus["data"]["content"]["index"] = 10 ** 9
    api = StandIn(three_days, lambda p: (200, [bogus], {}) if p.endswith("/latest") else None)
    try:
        with pytest.raises(SystemExit, match="implausible"):
            fetch(api, tmp_path / "raw")
    finally:
        api.close()
    assert not (tmp_path / "raw" / "latest.json").exists()


def test_gap_fill_stops_after_repeated_failures(three_days, tmp_path, fast_retries):
    """N3: the gap fill stops after 20 failed pulses in a row and says how to reset the end of the chain."""
    c = FakeChain(seed=13)
    for r in range(15):                                         # 14 empty rounds: fewer than 20 in a row
        c.round(r, "2024-01-01T10:00:00Z", "2024-01-01T10:00:01Z", "2024-01-01T10:00:02Z")
    api = StandIn(c, lambda p: (200, [], {}) if "/round/" in p and not p.endswith(("/latest", "/round/0"))
                  else (500, b"down", {}) if "/pulses/" in p else None)
    try:
        with pytest.raises(SystemExit, match="latest.json to reset"):
            fetch(api, tmp_path / "raw")
    finally:
        api.close()
    asked = {p for p in api.paths() if "/pulses/" in p}
    assert len(asked) == cc.MAX_CONSECUTIVE_FAILED


def test_partial_fetch_skips_the_gap_fill(three_days, tmp_path):
    api = StandIn(three_days)
    try:
        fetch(api, tmp_path / "raw", "--first", "3")
    finally:
        api.close()
    assert not any("/pulses/" in p for p in api.paths())


def test_damaged_rounds_file_message(three_days, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "rounds.jsonl").write_text('{"round":1,"body":"[1]"}\n', encoding="utf-8")
    api = StandIn(three_days)
    try:
        with pytest.raises(SystemExit, match="damaged"):
            fetch(api, raw)
    finally:
        api.close()


def test_deeply_nested_json_is_invalid():
    with pytest.raises(tv.Invalid):
        tv.loads("[" * 100000 + "]" * 100000)


def test_fetch_unsigned_latest_refused(three_days, tmp_path, fast_retries):
    """R1: a plausible but unsigned latest answer is refused, and never stored."""
    bogus = copy.deepcopy(three_days.pulses[12])
    bogus["data"]["content"]["payload"]["round"] = 3000
    bogus["data"]["content"]["index"] = 9000
    api = StandIn(three_days, lambda p: (200, [bogus], {}) if p.endswith("/latest") else None)
    try:
        with pytest.raises(SystemExit, match="does not verify"):
            fetch(api, tmp_path / "raw")
    finally:
        api.close()
    assert not (tmp_path / "raw" / "latest.json").exists()
    assert not any("/round/" in p and not p.endswith("/latest") for p in api.paths())


def test_fetch_stops_after_20_empty_rounds(tmp_path, fast_retries):
    """R1: a run of empty rounds (here a signed chain that jumps from round 2 to round 100) stops after 20."""
    c = FakeChain(seed=14)
    for r in (0, 1, 2, 100):
        c.round(r, "2024-01-01T10:00:00Z", "2024-01-01T10:00:01Z", "2024-01-01T10:00:02Z")
    api = StandIn(c)
    try:
        with pytest.raises(SystemExit, match="came back empty"):
            fetch(api, tmp_path / "raw")
    finally:
        api.close()
    asked = {p for p in api.paths() if "/round/" in p and not p.endswith("/latest")}
    assert len(asked) <= 3 + cc.MAX_CONSECUTIVE_FAILED + 4


def test_stored_latest_that_does_not_verify_is_replaced(three_days, tmp_path, fast_retries):
    raw = tmp_path / "raw"
    api = StandIn(three_days)
    try:
        fetch(api, raw)
        stored = tv.loads((raw / "latest.json").read_text(encoding="utf-8"))
        stored["top"] = 19
        (raw / "latest.json").write_text(json.dumps(stored), encoding="utf-8")
        fetch(api, raw)
    finally:
        api.close()
    assert tv.loads((raw / "latest.json").read_text(encoding="utf-8"))["top"] == 14
