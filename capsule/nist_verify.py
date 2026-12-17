"""
Offline verification of NIST Beacon 2.0 pulses, standard library only, as CONVENTION_v3.txt section 5 (iii)
requires: a pulse's signature verifies against a certificate whose SHA-512, over its DER encoding, is the pulse's
certificateId (and is listed in capsule/copies/CERTS.txt), and its outputValue is SHA-512 of the signed fields
followed by the signature, as NIST specifies for Beacon 2.0 (cipherSuite 0: SHA-512, RSA PKCS#1 v1.5). The signature
is RSASSA-PKCS1-v1_5 with SHA-512 over the signed fields; outputValue = SHA-512(signed fields || signature bytes),
the signature appended as is, with no length prefix. This is the format NIST's beacon signs and serves; it differs
from the 2019 draft NISTIR 8213 in three ways, recorded in NIST_NOTE_v1.txt.

The signed fields are serialized in order, each string or byte value as a 4-byte big-endian length then its bytes
(strings in UTF-8, byte values from their hex), cipherSuite, period and the status codes as 4-byte big-endian
integers, and chainIndex and pulseIndex as 8-byte big-endian integers:
  uri, version, cipherSuite, period, certificateId, chainIndex, pulseIndex, timeStamp, localRandomValue,
  external.sourceId, external.statusCode, external.value, the five listValues (previous, hour, day, month, year),
  precommitmentValue, statusCode.

  python nist_verify.py CERT.pem ... -- PULSE.json ...    # check pulses against certificates
"""
import base64
import hashlib
import json
import re
import struct
import sys


class Invalid(Exception):
    pass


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


# ---- certificates: PEM -> DER -> RSA public key ----
PEM = re.compile(r"-----BEGIN CERTIFICATE-----\s*([A-Za-z0-9+/=\s]+?)\s*-----END CERTIFICATE-----", re.ASCII)
RSA_OID = bytes.fromhex("2a864886f70d010101")              # 1.2.840.113549.1.1.1 rsaEncryption


def pem_to_der(text):
    found = PEM.findall(text)
    if len(found) != 1:
        raise Invalid("expected exactly one PEM certificate")
    try:
        return base64.b64decode("".join(found[0].split()), validate=True)
    except ValueError:
        raise Invalid("bad base64 in the PEM certificate") from None


def der_read(buf, pos):
    """One DER element at pos: (tag, content start, content end). Definite lengths only, minimal form."""
    if pos + 2 > len(buf):
        raise Invalid("DER: truncated")
    tag, n = buf[pos], buf[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        if k == 0 or k > 4 or pos + k > len(buf) or buf[pos] == 0:
            raise Invalid("DER: bad length")
        n = int.from_bytes(buf[pos:pos + k], "big")
        if n < 0x80:
            raise Invalid("DER: non-minimal length")
        pos += k
    if pos + n > len(buf):
        raise Invalid("DER: truncated")
    return tag, pos, pos + n


def der_children(buf, start, end):
    out, pos = [], start
    while pos < end:
        tag, s, e = der_read(buf, pos)
        out.append((tag, s, e))
        pos = e
    if pos != end:
        raise Invalid("DER: trailing bytes")
    return out


def der_uint(buf, s, e):
    if e == s or buf[s] & 0x80 or (e - s > 1 and buf[s] == 0 and not buf[s + 1] & 0x80):
        raise Invalid("DER: bad INTEGER")
    return int.from_bytes(buf[s:e], "big")


def rsa_key_from_der(der):
    """(n, e) of an X.509 certificate's RSA subject public key."""
    tag, s, e = der_read(der, 0)
    if tag != 0x30 or e != len(der):
        raise Invalid("certificate is not one DER SEQUENCE")
    cert = der_children(der, s, e)
    if len(cert) != 3 or cert[0][0] != 0x30:
        raise Invalid("certificate: expected tbsCertificate, algorithm, signature")
    tbs = der_children(der, cert[0][1], cert[0][2])
    i = 1 if tbs and tbs[0][0] == 0xA0 else 0                # optional [0] version
    if len(tbs) < i + 6:
        raise Invalid("tbsCertificate too short")
    tag, s, e = tbs[i + 5]                                      # subjectPublicKeyInfo
    spki = der_children(der, s, e)
    if tag != 0x30 or len(spki) != 2 or spki[0][0] != 0x30 or spki[1][0] != 0x03:
        raise Invalid("subjectPublicKeyInfo malformed")
    alg = der_children(der, spki[0][1], spki[0][2])
    if not alg or alg[0][0] != 0x06 or der[alg[0][1]:alg[0][2]] != RSA_OID:
        raise Invalid("certificate key is not RSA")
    bs, be = spki[1][1], spki[1][2]
    if be - bs < 1 or der[bs] != 0:
        raise Invalid("public key BIT STRING has unused bits")
    tag, s, e = der_read(der, bs + 1)
    if tag != 0x30 or e != be:
        raise Invalid("RSAPublicKey malformed")
    parts = der_children(der, s, e)
    if len(parts) != 2 or parts[0][0] != 0x02 or parts[1][0] != 0x02:
        raise Invalid("RSAPublicKey malformed")
    return der_uint(der, *parts[0][1:]), der_uint(der, *parts[1][1:])


def certificate_id(der):
    return hashlib.sha512(der).hexdigest()


# ---- RSASSA-PKCS1-v1_5 with SHA-512 ----
SHA512_PREFIX = bytes.fromhex("3051300d060960864801650304020305000440")


def rsa_sha512_verify(n, e, message, sig):
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = SHA512_PREFIX + hashlib.sha512(message).digest()
    return em == b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


# ---- pulses ----
HEX = re.compile(r"[0-9A-Fa-f]*", re.ASCII)
LIST_TYPES = ("previous", "hour", "day", "month", "year")
PULSE_KEYS = {"uri", "version", "cipherSuite", "period", "certificateId", "chainIndex", "pulseIndex", "timeStamp",
              "localRandomValue", "external", "listValues", "precommitmentValue", "statusCode", "signatureValue",
              "outputValue"}


def _hex(v, what):
    if not isinstance(v, str) or not HEX.fullmatch(v) or len(v) % 2:
        raise Invalid(f"{what} is not hex")
    return bytes.fromhex(v)


def _int(v, what):
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        raise Invalid(f"{what} is not a non-negative integer")
    return v


def _str(v, what):
    if not isinstance(v, str):
        raise Invalid(f"{what} is not a string")
    return v.encode("utf-8")


def _lv(b):
    return struct.pack(">I", len(b)) + b


def signed_bytes(p):
    """The serialized signed fields of a pulse (everything before signatureValue)."""
    if not isinstance(p, dict) or set(p) != PULSE_KEYS:
        raise Invalid("not a Beacon 2.0 pulse (unexpected fields)")
    ext = p["external"]
    if not isinstance(ext, dict) or set(ext) != {"sourceId", "statusCode", "value"}:
        raise Invalid("external malformed")
    lv = p["listValues"]
    if not isinstance(lv, list) or [x.get("type") if isinstance(x, dict) else None for x in lv] != list(LIST_TYPES):
        raise Invalid("listValues are not previous, hour, day, month, year")
    if p["cipherSuite"] != 0:
        raise Invalid(f"cipherSuite {p['cipherSuite']!r} is not 0 (SHA-512, RSA PKCS#1 v1.5)")
    out = [_lv(_str(p["uri"], "uri")), _lv(_str(p["version"], "version")),
           struct.pack(">I", _int(p["cipherSuite"], "cipherSuite")), struct.pack(">I", _int(p["period"], "period")),
           _lv(_hex(p["certificateId"], "certificateId")),
           struct.pack(">Q", _int(p["chainIndex"], "chainIndex")), struct.pack(">Q", _int(p["pulseIndex"], "pulseIndex")),
           _lv(_str(p["timeStamp"], "timeStamp")), _lv(_hex(p["localRandomValue"], "localRandomValue")),
           _lv(_hex(ext["sourceId"], "external.sourceId")), struct.pack(">I", _int(ext["statusCode"], "external.statusCode")),
           _lv(_hex(ext["value"], "external.value"))]
    for x in lv:
        if set(x) != {"uri", "type", "value"}:
            raise Invalid("listValues entry malformed")
        out.append(_lv(_hex(x["value"], f"listValues {x['type']}")))
    out += [_lv(_hex(p["precommitmentValue"], "precommitmentValue")), struct.pack(">I", _int(p["statusCode"], "statusCode"))]
    return b"".join(out)


def check_pulse(p, keys):
    """Verify one pulse. keys: {certificateId (lower-case hex): (n, e)}. Returns the pulse."""
    try:
        signed = signed_bytes(p)
        sig = _hex(p["signatureValue"], "signatureValue")
        output = _hex(p["outputValue"], "outputValue")
        cid = p["certificateId"].lower()
    except Invalid:
        raise
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, struct.error) as e:
        raise Invalid(f"malformed pulse: {e!r}") from None
    where = f"pulse {p.get('chainIndex')}/{p.get('pulseIndex')}"
    if cid not in keys:
        raise Invalid(f"{where}: no certificate held for {cid[:16]}...")
    if not rsa_sha512_verify(*keys[cid], signed, sig):
        raise Invalid(f"{where}: bad signature")
    if len(output) != 64 or hashlib.sha512(signed + sig).digest() != output:
        raise Invalid(f"{where}: outputValue is not SHA-512 of the signed fields and signature")
    return p


def load_certificate(pem_text):
    """(certificateId, (n, e)) of a PEM certificate."""
    der = pem_to_der(pem_text)
    return certificate_id(der), rsa_key_from_der(der)


def main(argv):
    if "--" not in argv:
        print(__doc__)
        return 2
    cut = argv.index("--")
    keys = {}
    for path in argv[1:cut]:
        with open(path, encoding="ascii") as f:
            cid, key = load_certificate(f.read())
        keys[cid] = key
        print(f"certificate {cid[:16]}...: RSA {key[0].bit_length()} bits")
    for path in argv[cut + 1:]:
        with open(path, encoding="utf-8") as f:
            doc = loads(f.read())
        p = check_pulse(doc["pulse"] if isinstance(doc, dict) and "pulse" in doc else doc, keys)
        print(f"pulse OK: chain {p['chainIndex']} index {p['pulseIndex']} {p['timeStamp']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Invalid as e:
        sys.exit(f"INVALID: {e}")
