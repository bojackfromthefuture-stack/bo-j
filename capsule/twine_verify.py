"""
Offline verification of Twine pulses (CURBy-Q), standard library only, as CONVENTION_v3.txt section 5 (iii)
requires: a pulse's CID is the CIDv1 (dag-cbor, sha3-512) of the DAG-CBOR encoding of its whole value
({content, signature}), and its compact JWS signature (RS256) verifies with the key in the chain's record, the
signed payload being the sha3-512 multihash (0x14 0x40 + 64-byte digest) of the DAG-CBOR encoding of its content.

Objects are taken as the Twine API serves them in DAG-JSON: {"cid": {"/": "<cid>"}, "data": {"content": ...,
"signature": "<jws>"}}, with links as {"/": "<cid>"} and bytes as {"/": {"bytes": "<base64>"}}.

  python twine_verify.py chain.json pulse.json ...     # verify a chain record and pulses (or lists of pulses)
"""
import base64
import hashlib
import json
import math
import re
import struct
import sys

SHA3_512 = 0x14
DAG_CBOR = 0x71


class Invalid(Exception):
    pass


# ---- CIDs (multibase base32 lower, prefix "b") ----
class CID:
    __slots__ = ("raw",)

    def __init__(self, raw):
        self.raw = bytes(raw)

    @classmethod
    def parse(cls, s):
        if not isinstance(s, str) or not s.startswith("b") or s != s.lower():
            raise Invalid(f"unsupported CID string: {s!r}")
        body = s[1:].upper()
        return cls(base64.b32decode(body + "=" * (-len(body) % 8)))

    def __str__(self):
        return "b" + base64.b32encode(self.raw).decode().rstrip("=").lower()

    def __eq__(self, other):
        return isinstance(other, CID) and self.raw == other.raw

    def __hash__(self):
        return hash(self.raw)


def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def multihash_sha3_512(data):
    return bytes([SHA3_512, 64]) + hashlib.sha3_512(data).digest()


def cid_v1_dag_cbor(data):
    return CID(varint(1) + varint(DAG_CBOR) + multihash_sha3_512(data))


# ---- strict JSON: no duplicate keys, no NaN/Infinity ----
def _no_dups(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise Invalid(f"duplicate JSON key {k!r}")
        d[k] = v
    return d


def _no_const(c):
    raise Invalid(f"non-JSON constant {c}")


def loads(text):
    try:
        return json.loads(text, object_pairs_hook=_no_dups, parse_constant=_no_const)
    except (ValueError, RecursionError) as e:
        raise Invalid(f"not JSON: {e!r}") from None


def load(f):
    return loads(f.read())


# ---- DAG-JSON -> values ----
def from_dag_json(v):
    if isinstance(v, dict):
        if "/" in v and len(v) == 1:
            x = v["/"]
            if isinstance(x, str):
                return CID.parse(x)
            if isinstance(x, dict) and set(x) == {"bytes"}:
                s = x["bytes"]
                return base64.b64decode(s + "=" * (-len(s) % 4), validate=True)
            raise Invalid("malformed DAG-JSON '/' object")
        return {k: from_dag_json(x) for k, x in v.items()}
    if isinstance(v, list):
        return [from_dag_json(x) for x in v]
    return v


# ---- DAG-CBOR (deterministic) ----
def _head(major, n):
    if n < 24:
        return bytes([major << 5 | n])
    for code, fmt, limit in ((24, ">B", 0xFF), (25, ">H", 0xFFFF), (26, ">I", 0xFFFFFFFF), (27, ">Q", 2**64 - 1)):
        if n <= limit:
            return bytes([major << 5 | code]) + struct.pack(fmt, n)
    raise Invalid("integer out of range")


def dag_cbor(v):
    if v is None:
        return b"\xf6"
    if v is True:
        return b"\xf5"
    if v is False:
        return b"\xf4"
    if isinstance(v, int):
        return _head(0, v) if v >= 0 else _head(1, -1 - v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            raise Invalid("DAG-CBOR forbids NaN and infinity")
        return b"\xfb" + struct.pack(">d", v)
    if isinstance(v, str):
        b = v.encode("utf-8")
        return _head(3, len(b)) + b
    if isinstance(v, (bytes, bytearray)):
        return _head(2, len(v)) + bytes(v)
    if isinstance(v, CID):
        b = b"\x00" + v.raw
        return b"\xd8\x2a" + _head(2, len(b)) + b
    if isinstance(v, list):
        return _head(4, len(v)) + b"".join(dag_cbor(x) for x in v)
    if isinstance(v, dict):
        keys = [(k.encode("utf-8"), k) for k in v]
        keys.sort(key=lambda kb: (len(kb[0]), kb[0]))
        return _head(5, len(v)) + b"".join(dag_cbor(k) + dag_cbor(v[k]) for _, k in keys)
    raise Invalid(f"cannot encode {type(v).__name__}")


# ---- RS256 (RSASSA-PKCS1-v1_5 with SHA-256) ----
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


B64URL = re.compile(r"[A-Za-z0-9_-]*", re.ASCII)


def b64url(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64url_strict(s):
    """JWS spelling only (RFC 7515): base64url, no padding, no other characters."""
    if not isinstance(s, str) or not B64URL.fullmatch(s) or len(s) % 4 == 1:
        raise Invalid("JWS part is not unpadded base64url")
    out = b64url(s)
    if base64.urlsafe_b64encode(out).decode().rstrip("=") != s:
        raise Invalid("JWS part is not canonical base64url")
    return out


def rs256_verify(jwk, signing_input, sig):
    if jwk.get("kty") != "RSA" or jwk.get("alg", "RS256") != "RS256":
        raise Invalid("chain key is not an RS256 RSA key")
    n = int.from_bytes(b64url(jwk["n"]), "big")
    e = int.from_bytes(b64url(jwk["e"]), "big")
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:                                  # RFC 8017 section 5.2.2; twine-core rejects it too
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = SHA256_PREFIX + hashlib.sha256(signing_input).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return em == expected


# ---- objects ----
def check_object(obj, key=None):
    """Verify one Twine object (as served, DAG-JSON) and return (cid, content). key: the chain record's JWK;
    None means the object is a chain record and is checked against its own key. Anything malformed is Invalid."""
    try:
        return _check_object(obj, key)
    except Invalid:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, RecursionError) as e:
        raise Invalid(f"malformed Twine object: {e!r}") from None


def _check_object(obj, key):
    if not isinstance(obj, dict) or not isinstance(obj.get("data"), dict):
        raise Invalid("not a Twine object {cid, data: {content, signature}}")
    if set(obj) != {"cid", "data"} or set(obj["data"]) != {"content", "signature"}:
        raise Invalid("not a Twine object {cid, data: {content, signature}}")
    stated = from_dag_json(obj["cid"])
    value = from_dag_json(obj["data"])
    content = value["content"]
    if not isinstance(stated, CID):
        raise Invalid("cid is not a link")
    if cid_v1_dag_cbor(dag_cbor(value)) != stated:
        raise Invalid(f"CID mismatch for {stated}")
    jwk = content["key"] if key is None else key
    parts = obj["data"]["signature"].split(".")
    if len(parts) != 3:
        raise Invalid("signature is not a compact JWS")
    header = loads(b64url_strict(parts[0]))
    if header.get("alg") != "RS256":
        raise Invalid(f"unexpected JWS alg {header.get('alg')!r}")
    if b64url_strict(parts[1]) != multihash_sha3_512(dag_cbor(content)):
        raise Invalid(f"JWS payload is not the multihash of the content, for {stated}")
    if not rs256_verify(jwk, (parts[0] + "." + parts[1]).encode("ascii"), b64url_strict(parts[2])):
        raise Invalid(f"bad signature on {stated}")
    return stated, content


def check_chain_record(obj, expected_cid=None):
    cid, content = check_object(obj)
    if expected_cid is not None and str(cid) != expected_cid:
        raise Invalid(f"chain record is {cid}, expected {expected_cid}")
    return cid, content["key"]


def check_pulse(obj, chain_cid, key):
    cid, content = check_object(obj, key)
    if not isinstance(content, dict) or content.get("chain") != chain_cid:
        raise Invalid(f"pulse {cid} is not on chain {chain_cid}")
    return cid, content


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        chain_cid, key = check_chain_record(load(f))
    print(f"chain record OK: {chain_cid}")
    n = 0
    for path in argv[2:]:
        with open(path, encoding="utf-8") as f:
            data = load(f)
        for obj in data if isinstance(data, list) else [data]:
            cid, content = check_pulse(obj, chain_cid, key)
            n += 1
            print(f"pulse OK: index {content['index']} {content['payload'].get('stage')} {cid}")
    print(f"{n} pulse(s) verified")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
