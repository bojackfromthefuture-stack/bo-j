"""Check capsule/copies/ the way CONVENTION_v3.txt section 5 reads it.

A copy counts only if INDEX.txt gives its SHA-256, its completed OpenTimestamps proof sits next to it as
<copy>.ots, and every pulse in it verifies. For each line of INDEX.txt this tool checks:
  - the file exists inside copies/ and has the SHA-256 given;
  - <file>.ots is an OpenTimestamps proof of that SHA-256 holding at least one Bitcoin attestation (a
    completed proof); the block heights are printed. Checking those blocks against Bitcoin itself needs
    `ots verify` with access to block headers, as timestamps/README.md explains;
  - the copy verifies offline: nist_days.json with copy_nist.py verify against copies/CERTS.txt and the
    pinned skip and correction lists, curbyq_runs.json with copy_curbyq.py verify.
It also lists files in copies/ that INDEX.txt does not name, which do not count.

  python check_copies.py                    check every copy INDEX.txt lists
  python check_copies.py --unlisted         also verify the copies INDEX.txt does not list yet (no proof
                                            needed), and print their SHA-256, for stamping

Standard library only, apart from the project's own copy_nist.py and copy_curbyq.py.
"""
import argparse
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
COPIES = os.path.join(HERE, "copies")
FIXED = {"README.md", "INDEX.txt", "CERTS.txt"}
KINDS = ("nist_days.json", "curbyq_runs.json")
MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
BITCOIN = bytes.fromhex("0588960d73d71901")         # the tag of a Bitcoin block header attestation
INDEX_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)", re.ASCII)


class Bad(Exception):
    pass


def read_index(path):
    """INDEX.txt: lines "<SHA-256, 64 lowercase hex>  <path inside copies/>"; blank lines and lines starting
    with # are ignored. Any other line, a path outside copies/, a path given twice or a file of a kind this
    project does not make is an error, so that nothing is silently dropped."""
    entries = []
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    if "\r" in text:
        raise Bad(f"{path} has CR line ends; INDEX.txt is kept with LF only, byte for byte")
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.startswith("#"):
            continue
        m = INDEX_LINE.fullmatch(line)
        if not m:
            raise Bad(f"{path} line {n} is not '<sha256>  <path>'")
        sha, rel = m.groups()
        parts = rel.split("/")
        if any(p in ("", ".", "..") for p in parts) or parts[0] in FIXED:
            raise Bad(f"{path} line {n}: {rel} is not a copy inside copies/")
        if parts[-1] not in KINDS:
            raise Bad(f"{path} line {n}: {rel} is not one of {', '.join(KINDS)}")
        if rel in (r for _, r in entries):
            raise Bad(f"{path} line {n}: {rel} is listed twice")
        entries.append((sha, rel))
    return entries


def _varint(data, i):
    n = shift = 0
    while True:
        b = data[i]
        n |= (b & 0x7f) << shift
        i += 1
        if not b & 0x80:
            return n, i
        shift += 7


def proof_blocks(data, sha):
    """The Bitcoin block heights a completed OpenTimestamps proof of SHA-256 `sha` names, in file order."""
    if not data.startswith(MAGIC) or len(data) < len(MAGIC) + 34:
        raise Bad("not an OpenTimestamps proof")
    if data[len(MAGIC)] != 1 or data[len(MAGIC) + 1] != 0x08:
        raise Bad("not a version-1 proof of a SHA-256")
    if data[len(MAGIC) + 2:len(MAGIC) + 34].hex() != sha:
        raise Bad(f"the proof is of SHA-256 {data[len(MAGIC) + 2:len(MAGIC) + 34].hex()}, not of this file")
    heights, i = [], data.find(BITCOIN)
    while i != -1:
        try:
            length, j = _varint(data, i + len(BITCOIN))
            height, k = _varint(data, j)
        except IndexError:
            raise Bad("truncated Bitcoin attestation") from None
        if k != j + length:
            raise Bad("malformed Bitcoin attestation")
        heights.append(height)
        i = data.find(BITCOIN, i + 1)
    if not heights:
        raise Bad("the proof is not complete: it holds no Bitcoin attestation yet (run ots upgrade)")
    return heights


def proof_calendars(data):
    """The calendar addresses named in a proof: those it was submitted to and has not yet heard back from,
    and, where the client keeps them, those that answered."""
    return sorted(set(m.decode() for m in re.findall(rb"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._/-]*)?", data)))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_copy(path, certs):
    """Run the project's offline verifier for this kind of copy; raise Bad if it refuses the copy."""
    sys.path.insert(0, HERE)
    try:
        if os.path.basename(path) == "nist_days.json":
            import copy_nist
            argv = ["verify", path, "--certs", certs]
            run = copy_nist.main
        else:
            import copy_curbyq
            argv = ["verify", path]
            run = copy_curbyq.main
        try:
            run(argv)
        except SystemExit as e:
            if e.code not in (None, 0):
                raise Bad(f"{path} does not verify: {e.code}") from None
    finally:
        sys.path.remove(HERE)


def all_files(folder):
    out = set()
    for root, _, files in os.walk(folder):
        for name in files:
            out.add(os.path.relpath(os.path.join(root, name), folder).replace(os.sep, "/"))
    return out


def check(folder=COPIES, unlisted=False):
    """Check the copies folder; return the number of problems found (0: every listed copy counts)."""
    certs = os.path.join(folder, "CERTS.txt")
    problems = 0
    entries = read_index(os.path.join(folder, "INDEX.txt"))
    print(f"INDEX.txt lists {len(entries)} copies")
    for sha, rel in entries:
        path = os.path.join(folder, *rel.split("/"))
        try:
            if not os.path.isfile(path):
                raise Bad("the file is missing")
            have = sha256_file(path)
            if have != sha:
                raise Bad(f"its SHA-256 is {have}, not the one INDEX.txt gives")
            if not os.path.isfile(path + ".ots"):
                raise Bad(f"{rel}.ots, its completed proof, is missing")
            with open(path + ".ots", "rb") as f:
                data = f.read()
            heights = proof_blocks(data, sha)
            calendars = proof_calendars(data)
            print(f"== {rel}: SHA-256 {sha}, proof completed in Bitcoin block(s) "
                  f"{', '.join(map(str, heights))}; calendars named: {', '.join(calendars) or 'none'}")
            if len(calendars) < 2:
                print(f"note: section 7 asks that each copy go to at least two calendars; this proof names "
                      f"{len(calendars)}")
            verify_copy(path, certs)
        except Bad as e:
            problems += 1
            print(f"PROBLEM: {rel}: {e}")
    listed = {rel for _, rel in entries} | {rel + ".ots" for _, rel in entries}
    for rel in sorted(all_files(folder) - listed - FIXED):
        path = os.path.join(folder, *rel.split("/"))
        if unlisted and rel.rsplit("/", 1)[-1] in KINDS:
            print(f"== not listed yet (does not count until INDEX.txt lists it with its completed proof): {rel}")
            print(f"   SHA-256 {sha256_file(path)}")
            try:
                verify_copy(path, certs)
            except Bad as e:
                problems += 1
                print(f"PROBLEM: {rel}: {e}")
        else:
            print(f"note: {rel} is not listed in INDEX.txt, so it does not count")
    if problems:
        print(f"{problems} problem(s)")
    else:
        print(f"OK: all {len(entries)} copies INDEX.txt lists count" if entries else "OK, but no copy counts yet")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folder", default=COPIES, help=argparse.SUPPRESS)
    ap.add_argument("--unlisted", action="store_true", help="also verify copies INDEX.txt does not list yet")
    a = ap.parse_args(argv)
    try:
        problems = check(a.folder, a.unlisted)
    except (Bad, OSError, UnicodeDecodeError) as e:
        sys.exit(f"INVALID: {e}")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
