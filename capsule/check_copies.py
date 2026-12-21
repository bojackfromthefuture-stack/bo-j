"""Check capsule/copies/ the way CONVENTION_v3.txt section 5 reads it.

A copy counts only if INDEX.txt gives its SHA-256, its completed OpenTimestamps proof sits next to it as
<copy>.ots, and every pulse in it verifies. For each line of INDEX.txt this tool checks:
  - the file exists inside copies/ and has the SHA-256 given;
  - <file>.ots is a completed OpenTimestamps proof of that SHA-256: replayed operation by operation
    (ots_proof.py), it holds at least one Bitcoin attestation, and every Bitcoin attestation commits to the
    Merkle root that timestamps/BLOCKS.txt records for that block, checked there against Bitcoin;
  - the copy verifies offline: nist_days.json with copy_nist.py verify against copies/CERTS.txt and the
    pinned skip and correction lists, curbyq_runs.json with copy_curbyq.py verify.
  - in a git repository, that INDEX.txt, CERTS.txt, every listed copy and its proof are committed as ordinary
    files (not symlinks) and unchanged since the commit; the branch and commit checked are printed. Section 5
    counts only what is on branch ccr-98809c42-ig5pwq in the Software Heritage snapshot, so run this on a fresh
    clone of that branch after merging, before asking Software Heritage to save it.
It also lists files in copies/ that INDEX.txt does not name, which do not count.

  python check_copies.py                    check every copy INDEX.txt lists
  python check_copies.py --unlisted         also verify the copies INDEX.txt does not list yet (no proof
                                            needed), and print their SHA-256, for stamping

Standard library only, apart from the project's own copy_nist.py and copy_curbyq.py.
"""
import argparse
import datetime as dt
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                    # so that `python -I check_copies.py` finds ots_proof.py too
    sys.path.insert(0, HERE)
import ots_proof  # noqa: E402
COPIES = os.path.join(HERE, "copies")
BLOCKS = os.path.join(HERE, "timestamps", "BLOCKS.txt")
FIXED = {"README.md", "INDEX.txt", "CERTS.txt"}
KINDS = ("nist_days.json", "curbyq_runs.json")
INDEX_LINE = re.compile(r"([0-9a-f]{64})  (\d{4}-\d{2}-\d{2}/(?:nist_days|curbyq_runs)\.json)", re.ASCII)
Bad = ots_proof.Bad


def valid_day(day):
    try:
        dt.date.fromisoformat(day)
        return len(day) == 10
    except ValueError:
        return False


def read_index(path):
    """INDEX.txt: lines "<SHA-256, 64 lowercase hex>  <YYYY-MM-DD>/<nist_days.json or curbyq_runs.json>", the
    folder being the UTC day the copy was made and the last day it holds; blank lines and lines starting with #
    are ignored. Any other line, or a path given twice, is an error, so that nothing is silently dropped."""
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
        if not valid_day(rel.split("/")[0]):
            raise Bad(f"{path} line {n}: {rel.split('/')[0]} is not a date")
        if rel in (r for _, r in entries):
            raise Bad(f"{path} line {n}: {rel} is listed twice")
        entries.append((sha, rel))
    return entries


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


def check_dates(path, rel):
    """The folder names the UTC day the copy was made, and a NIST copy holds every day up to and including it
    (section 7, "to the copy's date"; the last copy is made on 31 December 2029 after 00:05 UTC). A NIST copy
    that ends the day before is allowed, with a note: if NIST had not published that day's first pulse when the
    copy was made (an outage), no copy made that day can hold it. Returns that note, or None."""
    import json
    day = rel.split("/")[0]
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    made = doc.get("made_utc")
    if not isinstance(made, str) or made[:10] != day:
        raise Bad(f"the copy was made on {str(made)[:10]}, not on {day}, the day its folder names")
    if rel.endswith("nist_days.json"):
        last = doc.get("last_day")
        before = (dt.date.fromisoformat(day) - dt.timedelta(1)).isoformat()
        if last == before:                  # the making day's first pulse was not out (an outage): nothing to hold
            return (f"{rel} ends on {last}, the day before it was made: NIST had not published {day}'s first "
                    f"pulse when the copy was made. If it does later that day, remake the copy")
        if last != day:
            raise Bad(f"the copy ends on {last}, not on {day}, the day it was made; make copies with fetch --last "
                      f"set to the making day")
    return None


def all_files(folder):
    out = set()
    for root, _, files in os.walk(folder):
        for name in files:
            out.add(os.path.relpath(os.path.join(root, name), folder).replace(os.sep, "/"))
    return out


def git(folder, *args):
    """Run git in `folder`; None if git or a repository is not there."""
    try:
        r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, check=False)
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def committed(folder, names):
    """In a git repository: refuse any of `names` (paths inside folder) that is not committed as an ordinary
    file, or that differs from the commit. Returns a line naming the branch and commit, or None outside git."""
    top = git(folder, "rev-parse", "--show-toplevel")
    if top is None:
        if any(os.path.exists(os.path.join(d, ".git")) for d in parents(folder)):
            try:
                r = subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"], capture_output=True,
                                   text=True, check=False)
                why = (r.stderr or r.stdout).strip() or f"git exited with status {r.returncode}"
            except OSError as e:
                why = f"git could not be started ({e}): install git or put it on PATH"
            raise Bad(f"this folder is in a git repository, but git refused to check it: {why}. Fix that, or use "
                      f"--no-git and check what is committed another way")
        return None
    for name in names:
        listed = git(folder, "ls-files", "-s", "--", name)
        if not listed:
            raise Bad(f"{name} is not committed (git does not track it)")
        mode, blob = listed.split()[:2]
        if mode != "100644":
            raise Bad(f"{name} is committed with mode {mode}, not as an ordinary file")
        head = (git(folder, "rev-parse", f"HEAD:./{name}") or "").strip()
        here = (git(folder, "hash-object", "--no-filters", "--", name) or "").strip()   # the bytes on disk
        if not here or blob != head or here != head:       # index flags such as skip-worktree cannot hide this
            raise Bad(f"{name} differs from the commit; commit or restore it first")
    branch = (git(folder, "rev-parse", "--abbrev-ref", "HEAD") or "?").strip()
    commit = (git(folder, "rev-parse", "HEAD") or "?").strip()
    return f"git: branch {branch}, commit {commit}"


def parents(folder):
    d = os.path.abspath(folder)
    while True:
        yield d
        up = os.path.dirname(d)
        if up == d:
            return
        d = up


def check(folder=COPIES, unlisted=False, blocks_path=BLOCKS, use_git=True):
    """Check the copies folder; return the number of problems found (0: every listed copy counts)."""
    certs = os.path.join(folder, "CERTS.txt")
    problems = 0
    for name in ("INDEX.txt", "CERTS.txt"):
        if os.path.islink(os.path.join(folder, name)):
            raise Bad(f"{name} is a symlink")
    entries = read_index(os.path.join(folder, "INDEX.txt"))
    blocks = ots_proof.read_blocks(blocks_path)
    git_checked = False
    if use_git:
        try:
            names = ["INDEX.txt", "CERTS.txt"] + [r for _, rel in entries for r in (rel, rel + ".ots")]
            if os.path.abspath(blocks_path) == os.path.abspath(BLOCKS):
                names.append(os.path.relpath(BLOCKS, folder).replace(os.sep, "/"))
            where = committed(folder, names)
            git_checked = where is not None
            print(where or "note: not a git repository, so what is committed was not checked")
        except Bad as e:
            problems += 1
            print(f"PROBLEM: {e}")
    else:
        print("note: --no-git: what is committed was not checked")
    print(f"INDEX.txt lists {len(entries)} copies")
    for sha, rel in entries:
        path = os.path.join(folder, *rel.split("/"))
        try:
            for p in (path, path + ".ots"):
                if os.path.islink(p):
                    raise Bad(f"{os.path.basename(p)} is a symlink, not the file itself")
            if not os.path.isfile(path):
                raise Bad("the file is missing")
            have = sha256_file(path)
            if have != sha:
                raise Bad(f"its SHA-256 is {have}, not the one INDEX.txt gives")
            if not os.path.isfile(path + ".ots"):
                raise Bad(f"{rel}.ots, its completed proof, is missing")
            with open(path + ".ots", "rb") as f:
                data = f.read()
            heights = ots_proof.bitcoin_roots(data, sha, blocks)
            print(f"== {rel}: SHA-256 {sha}; its proof replays to the Merkle root of Bitcoin block(s) "
                  f"{', '.join(map(str, heights))} as timestamps/BLOCKS.txt records them")
            note = check_dates(path, rel)
            if note:
                print(f"note: {note}")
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
                if not INDEX_LINE.fullmatch("0" * 64 + "  " + rel) or not valid_day(rel.split("/")[0]):
                    raise Bad("not at copies/<YYYY-MM-DD>/<nist_days.json or curbyq_runs.json>")
                note = check_dates(path, rel)
                if note:
                    print(f"note: {note}")
                verify_copy(path, certs)
            except Bad as e:
                problems += 1
                print(f"PROBLEM: {rel}: {e}")
        else:
            print(f"note: {rel} is not listed in INDEX.txt, so it does not count")
    if problems:
        print(f"{problems} problem(s)")
    elif entries and git_checked:
        print(f"OK: all {len(entries)} copies INDEX.txt lists are present, unchanged, committed in Bitcoin blocks "
              f"recorded in timestamps/BLOCKS.txt, and verify offline")
    elif entries:
        print(f"OK: all {len(entries)} copies INDEX.txt lists are present, committed in Bitcoin blocks recorded in "
              f"timestamps/BLOCKS.txt, and verify offline (what git has committed was not checked)")
    else:
        print("OK, but INDEX.txt lists no copy yet")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folder", default=COPIES, help=argparse.SUPPRESS)
    ap.add_argument("--unlisted", action="store_true", help="also verify copies INDEX.txt does not list yet")
    ap.add_argument("--no-git", action="store_true", help="do not check what git has committed (outside a clone)")
    a = ap.parse_args(argv)
    try:
        problems = check(a.folder, a.unlisted, use_git=not a.no_git)
    except (Bad, OSError, UnicodeDecodeError) as e:
        sys.exit(f"INVALID: {e}")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
