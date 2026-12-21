"""Read an OpenTimestamps proof and replay it: from the file's SHA-256, through every operation, to the Bitcoin
block Merkle roots it commits to. Standard library only.

A proof is the file header (magic, version 1, the hash operation and the file's digest), then a tree of
operations ending in attestations. Replaying the operations on the digest gives, at each Bitcoin attestation,
the Merkle root of the block it names (in the byte order of the block header). The root is only meaningful if
that block, at that height of Bitcoin's main chain, has that Merkle root: compare it with a node, an explorer
or timestamps/BLOCKS.txt, which records blocks checked that way.

The format follows python-opentimestamps (opentimestamps/core/timestamp.py, op.py, notary.py): an attestation
is the tag 0x00, an 8-byte attestation tag and a length-prefixed payload; 0xff marks a fork, which is followed by
one branch and then the rest; unary operations are sha1 (0x02), ripemd160 (0x03), sha256 (0x08), keccak256
(0x67); binary operations append (0xf0) and prepend (0xf1) take a length-prefixed argument; reverse (0xf2) and
hexlify (0xf3) take none.
"""
import hashlib

MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
BITCOIN = bytes.fromhex("0588960d73d71901")
PENDING = bytes.fromhex("83dfe30d2ef90c8e")
MAX_MSG = 4096          # python-opentimestamps refuses longer messages and arguments
MAX_DEPTH = 256


class Bad(Exception):
    pass


class _Reader:
    def __init__(self, data):
        self.data, self.i = data, 0

    def take(self, n):
        if self.i + n > len(self.data):
            raise Bad("the proof is truncated")
        out = self.data[self.i:self.i + n]
        self.i += n
        return out

    def varuint(self):
        n = shift = 0
        while True:
            b = self.take(1)[0]
            n |= (b & 0x7f) << shift
            if not b & 0x80:
                return n
            shift += 7
            if shift > 63:
                raise Bad("a number in the proof is too long")

    def varbytes(self, limit=MAX_MSG):
        n = self.varuint()
        if n > limit:
            raise Bad(f"a field of {n} bytes is longer than allowed")
        return self.take(n)


def _ripemd160(m):
    try:
        return hashlib.new("ripemd160", m).digest()
    except ValueError:
        raise Bad("this Python has no ripemd160; check the proof with ots verify") from None


UNARY = {0x02: lambda m: hashlib.sha1(m).digest(), 0x03: _ripemd160, 0x08: lambda m: hashlib.sha256(m).digest(),
         0xf2: lambda m: m[::-1], 0xf3: lambda m: m.hex().encode()}


def _walk(r, msg, out, depth):
    if depth > MAX_DEPTH:
        raise Bad("the proof is nested too deeply")
    tag = r.take(1)[0]
    while tag == 0xff:                                  # a fork: one branch, then the rest
        _step(r, r.take(1)[0], msg, out, depth)
        tag = r.take(1)[0]
    _step(r, tag, msg, out, depth)


def _step(r, tag, msg, out, depth):
    if tag == 0x00:                                     # an attestation of msg
        kind = r.take(8)
        payload = r.varbytes(8192)
        if kind == BITCOIN:
            p = _Reader(payload)
            height = p.varuint()
            if p.i != len(payload):
                raise Bad("a Bitcoin attestation has trailing bytes")
            if len(msg) != 32:
                raise Bad("a Bitcoin attestation is of a message that is not 32 bytes")
            out.append(("bitcoin", height, msg[::-1].hex()))   # root as explorers show it
        elif kind == PENDING:
            p = _Reader(payload)
            uri = p.varbytes(1000)
            if p.i != len(payload):
                raise Bad("a pending attestation has trailing bytes")
            out.append(("pending", uri.decode("ascii", "replace"), None))
        else:
            out.append(("other", kind.hex(), None))
        return
    if tag in UNARY:
        result = UNARY[tag](msg)
    elif tag in (0xf0, 0xf1):
        arg = r.varbytes()
        if not arg:
            raise Bad("an append or prepend with an empty argument")
        result = msg + arg if tag == 0xf0 else arg + msg
    elif tag == 0x67:
        raise Bad("keccak256 is not supported here; check the proof with ots verify")
    else:
        raise Bad(f"unknown operation 0x{tag:02x} in the proof")
    if len(result) > MAX_MSG:
        raise Bad("a message in the proof is longer than allowed")
    _walk(r, result, out, depth + 1)


def replay(data):
    """(file SHA-256 as hex, [(kind, height or calendar, Merkle root or None), ...]) for a proof of a SHA-256.
    Every byte must be read: trailing bytes, unknown operations and malformed fields are refused."""
    r = _Reader(data)
    if r.take(len(MAGIC)) != MAGIC:
        raise Bad("not an OpenTimestamps proof")
    if r.varuint() != 1:
        raise Bad("not a version-1 proof")
    if r.take(1)[0] != 0x08:
        raise Bad("not a proof of a SHA-256")
    digest = r.take(32)
    out = []
    _walk(r, digest, out, 0)
    if r.i != len(data):
        raise Bad("the proof has trailing bytes")
    return digest.hex(), out


def read_blocks(path):
    """timestamps/BLOCKS.txt: '<height>  <block hash>  <Merkle root>  <mined, UTC>  <how it was checked>' per
    line, roots and hashes as explorers show them; # comments. Returns {height: (hash, root)}."""
    blocks = {}
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split()
            if (len(parts) < 4 or not parts[0].isdigit() or len(parts[1]) != 64 or len(parts[2]) != 64
                    or any(c not in "0123456789abcdef" for c in parts[1] + parts[2])):
                raise Bad(f"{path} line {n} is not '<height>  <hash>  <root>  <mined>  <source>'")
            if int(parts[0]) in blocks:
                raise Bad(f"{path} line {n}: block {parts[0]} is listed twice")
            blocks[int(parts[0])] = (parts[1], parts[2])
    return blocks


def bitcoin_roots(data, sha, blocks):
    """Check a proof of SHA-256 `sha`: it must replay, hold at least one Bitcoin attestation, and every Bitcoin
    attestation's Merkle root must be that of the block of that height in `blocks`. Returns the heights."""
    digest, atts = replay(data)
    if digest != sha:
        raise Bad(f"the proof is of SHA-256 {digest}, not of this file")
    found = [(h, root) for kind, h, root in atts if kind == "bitcoin"]
    if not found:
        raise Bad("the proof is not complete: it holds no Bitcoin attestation yet (run ots upgrade)")
    for h, root in found:
        if h not in blocks:
            raise Bad(f"block {h} is not in timestamps/BLOCKS.txt: check its Merkle root with ots verify or an "
                      f"explorer and add it")
        if blocks[h][1] != root:
            raise Bad(f"the proof commits to Merkle root {root} in block {h}, but that block's root is "
                      f"{blocks[h][1]}")
    return [h for h, _ in found]


def calendars(data):
    """The calendars a proof was submitted to and is still waiting on (its pending attestations)."""
    return sorted(c for kind, c, _ in replay(data)[1] if kind == "pending")
