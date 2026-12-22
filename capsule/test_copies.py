"""check_copies.py and ots_proof.py: INDEX.txt, the completed proofs, what git has committed, and the copies in
capsule/copies/. The probes of the PR #33 audit (M-1, M-2, L-1) are among them."""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess

import pytest

import check_copies as cc
import ots_proof as op

HERE = pathlib.Path(__file__).resolve().parent
NOTE_A_PROOF = HERE / "timestamps" / "NIST_NOTE_v1_A.txt.ots"
NOTE_A_SHA = "9914dfa8b353bb40310bf00e3d411a794bb7d5f1c0f678dd5b75ffd94bfd7834"
BLOCKS = op.read_blocks(cc.BLOCKS)
SHA = "a" * 64


def varuint(n):
    out = bytearray()
    while True:
        b, n = n & 0x7f, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def varbytes(b):
    return varuint(len(b)) + b


def head(sha):
    return op.MAGIC + b"\x01\x08" + bytes.fromhex(sha)


def bitcoin(height):
    return b"\x00" + op.BITCOIN + varbytes(varuint(height))


def pending(uri):
    return b"\x00" + op.PENDING + varbytes(varbytes(uri.encode()))


# ---- INDEX.txt ----

def write_index(tmp_path, text):
    p = tmp_path / "INDEX.txt"
    p.write_bytes(text.encode())
    return p


def test_index_refuses_an_impossible_date(tmp_path):
    """N-G (re-check of 69dd047): a clean refusal, not a traceback."""
    with pytest.raises(cc.Bad, match="2026-13-40 is not a date"):
        cc.read_index(write_index(tmp_path, f"{SHA}  2026-13-40/nist_days.json\n"))


def test_every_path_the_git_check_covers_keeps_its_bytes():
    """Every file committed() compares byte for byte is -text, so no checkout's line-ending setting changes it."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    if subprocess.run(["git", "-C", cc.COPIES, "rev-parse", "--git-dir"], capture_output=True).returncode != 0:
        pytest.skip("not a git clone (an archive copy): there are no attributes to check")
    names = ["INDEX.txt", "CERTS.txt", "../timestamps/BLOCKS.txt"]
    names += [r for _, rel in cc.read_index(cc.os.path.join(cc.COPIES, "INDEX.txt")) for r in (rel, rel + ".ots")]
    out = subprocess.run(["git", "-C", cc.COPIES, "check-attr", "text", "--", *names], capture_output=True,
                         text=True, check=True).stdout
    assert out.count(": text: unset") == len(names), out


@pytest.mark.parametrize("line", [
    f"{SHA} 2026-12-18/nist_days.json",                 # one space
    f"{SHA.upper()}  2026-12-18/nist_days.json",        # upper case
    f"{SHA}  ../nist_days.json",
    f"{SHA}  2026-12-18/../nist_days.json",
    f"{SHA}  /tmp/nist_days.json",
    f"{SHA}  CERTS.txt",
    f"{SHA}  2026-12-18/notes.txt",
    f"{SHA}  2026-12-18\\nist_days.json",
    f"{SHA}  first/nist_days.json",                    # folder not a date
    f"{SHA}  2026-12-18/sub/nist_days.json",
    f"{SHA}  2026-12-18/NIST_DAYS.json",
])
def test_index_lines_refused(tmp_path, line):
    with pytest.raises(cc.Bad, match="is not"):
        cc.read_index(write_index(tmp_path, f"# comment\n{line}\n"))


def test_index_refuses_duplicates_and_cr(tmp_path):
    with pytest.raises(cc.Bad, match="listed twice"):
        cc.read_index(write_index(tmp_path, f"{SHA}  2026-12-20/nist_days.json\n{'b' * 64}  2026-12-20/nist_days.json\n"))
    with pytest.raises(cc.Bad, match="CR line ends"):
        cc.read_index(write_index(tmp_path, f"{SHA}  2026-12-20/nist_days.json\r\n"))


def test_index_reads_entries(tmp_path):
    p = write_index(tmp_path, f"# c\n\n{SHA}  2026-12-20/nist_days.json\n{'b' * 64}  2026-12-20/curbyq_runs.json\n")
    assert cc.read_index(p) == [(SHA, "2026-12-20/nist_days.json"), ("b" * 64, "2026-12-20/curbyq_runs.json")]


# ---- proofs (M-1) ----

def test_every_real_proof_replays_to_its_blocks():
    data = NOTE_A_PROOF.read_bytes()
    assert op.bitcoin_roots(data, NOTE_A_SHA, BLOCKS) == [980711, 980715, 980710]
    assert len(op.calendars(data)) >= 2
    with pytest.raises(op.Bad, match="not of this file"):
        op.bitcoin_roots(data, SHA, BLOCKS)


def test_a_grafted_proof_is_refused():
    """The audit's M-1 fixture: note A's operations on another file's digest lead to roots no block has."""
    tail = NOTE_A_PROOF.read_bytes()[len(op.MAGIC) + 34:]
    curby = "a3b00f67eb5846a5b49d63fdf0b9082ac6eec821f7266622362b825e14ae950c"     # the 2026-12-18 CURBy-Q copy
    with pytest.raises(op.Bad, match=r"commits to Merkle root 9a60c71e.* in block 980711"):
        op.bitcoin_roots(head(curby) + tail, curby, BLOCKS)


@pytest.mark.parametrize("body, match", [
    (pending("https://a.pool.opentimestamps.org"), "not complete"),
    # the Bitcoin tag inside an append operand is data, not an attestation
    (b"\xf0" + varbytes(op.BITCOIN + b"\x02\x01\x01") + pending("https://x.example"), "not complete"),
    (bitcoin(1), "block 1 is not in timestamps/BLOCKS.txt"),
    (bitcoin(2_000_000), "block 2000000 is not in timestamps/BLOCKS.txt"),
    (bitcoin(980711), "commits to Merkle root"),              # a real height, but not this digest's root
    (bitcoin(980711) + b"\x00", "trailing bytes"),
    (b"\x99" + bitcoin(980711), "unknown operation 0x99"),
    (b"\xf0", "truncated"),
    (b"\xf0" + varbytes(b""), "empty argument"),
    (b"\x67" + bitcoin(1), "keccak256"),
])
def test_proofs_that_commit_nothing_are_refused(body, match):
    with pytest.raises(op.Bad, match=match):
        op.bitcoin_roots(head(SHA) + body, SHA, BLOCKS)


def test_a_proof_needs_the_right_header():
    with pytest.raises(op.Bad, match="not an OpenTimestamps proof"):
        op.replay(b"x" + head(SHA)[1:] + bitcoin(1))
    with pytest.raises(op.Bad, match="not a proof of a SHA-256"):
        op.replay(op.MAGIC + b"\x01\x02" + bytes(20) + bitcoin(1))
    with pytest.raises(op.Bad, match="version-1"):
        op.replay(op.MAGIC + b"\x02\x08" + bytes(32) + bitcoin(1))


def test_forks_and_operations_replay():
    """sha256, append, prepend, reverse, hexlify and a fork, replayed by hand."""
    d = bytes.fromhex(SHA)
    a = hashlib.sha256(b"P" + d + b"A").digest()
    b = d[::-1]
    body = (b"\xff" + b"\xf0" + varbytes(b"A") + b"\xf1" + varbytes(b"P") + b"\x08" + bitcoin(7)
            + b"\xf2" + bitcoin(8))
    digest, atts = op.replay(head(SHA) + body)
    assert digest == SHA
    assert atts == [("bitcoin", 7, a[::-1].hex()), ("bitcoin", 8, b[::-1].hex())]
    _, atts = op.replay(head(SHA) + b"\xf3" + pending("https://c.example"))
    assert atts == [("pending", "https://c.example", None)]


def test_blocks_file_is_strict(tmp_path):
    p = tmp_path / "B.txt"
    p.write_text(f"1  {'0' * 64}  {'1' * 64}  2026-01-01T00:00:00Z  x\n1  {'0' * 64}  {'1' * 64}  t  x\n")
    with pytest.raises(op.Bad, match="listed twice"):
        op.read_blocks(p)
    p.write_text(f"1  {'0' * 64}  {'G' * 64}  t  x\n")
    with pytest.raises(op.Bad, match="is not"):
        op.read_blocks(p)


# ---- a small copies folder ----

def made_on(src, day, last_day=None):
    """A copy of src rewritten as made on `day` (and, for NIST, ending on last_day)."""
    doc = json.loads(src.read_text(encoding="utf-8"))
    doc["made_utc"] = f"{day}T00:10:00Z"
    if last_day:
        doc["last_day"] = last_day
    return json.dumps(doc).encode()


def small_folder(tmp_path, day="2026-12-17", with_proof=True, sha=None):
    """A copies folder listing the project's CURBy-Q copy, with a proof whose block is in its own BLOCKS file.
    The CURBy-Q verifier does not read made_utc's value, so the copy still verifies."""
    folder = tmp_path / "copies"
    (folder / day).mkdir(parents=True)
    shutil.copy(HERE / "copies" / "CERTS.txt", folder / "CERTS.txt")
    src = next((HERE / "copies").glob("*/curbyq_runs.json"))
    data = made_on(src, day)
    (folder / day / "curbyq_runs.json").write_bytes(data)
    real = hashlib.sha256(data).hexdigest()
    (folder / "INDEX.txt").write_bytes(f"{sha or real}  {day}/curbyq_runs.json\n".encode())
    blocks = tmp_path / "BLOCKS.txt"
    # a Bitcoin attestation directly on the digest: the block's root is then the digest, byte-reversed
    blocks.write_text(f"5  {'0' * 64}  {bytes.fromhex(real)[::-1].hex()}  2026-12-17T00:00:00Z  test\n")
    if with_proof:
        (folder / day / "curbyq_runs.json.ots").write_bytes(head(real) + bitcoin(5))
    return folder, blocks


def test_a_listed_copy_with_its_proof_counts(tmp_path, capsys):
    folder, blocks = small_folder(tmp_path)
    assert cc.check(str(folder), blocks_path=str(blocks), use_git=False) == 0
    out = capsys.readouterr().out
    assert "OK: all 1 copies INDEX.txt lists are present" in out and "--no-git" in out


@pytest.mark.parametrize("kwargs, match", [
    ({"with_proof": False}, "its completed proof, is missing"),
    ({"sha": "c" * 64}, "not the one INDEX.txt gives"),
])
def test_a_listed_copy_that_does_not_count(tmp_path, capsys, kwargs, match):
    folder, blocks = small_folder(tmp_path, **kwargs)
    assert cc.check(str(folder), blocks_path=str(blocks), use_git=False) == 1
    assert match in capsys.readouterr().out


def test_a_proof_in_an_unrecorded_block_does_not_count(tmp_path, capsys):
    folder, _ = small_folder(tmp_path)
    assert cc.check(str(folder), use_git=False) == 1               # the project's BLOCKS.txt has no block 5
    assert "block 5 is not in timestamps/BLOCKS.txt" in capsys.readouterr().out


def test_a_copy_made_on_another_day_than_its_folder_does_not_count(tmp_path, capsys):
    folder, blocks = small_folder(tmp_path, day="2026-12-17")
    f = folder / "2026-12-17" / "curbyq_runs.json"
    data = made_on(f, "2026-12-16")
    f.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    (folder / "INDEX.txt").write_bytes(f"{sha}  2026-12-17/curbyq_runs.json\n".encode())
    (folder / "2026-12-17" / "curbyq_runs.json.ots").write_bytes(head(sha) + bitcoin(5))
    blocks.write_text(f"5  {'0' * 64}  {bytes.fromhex(sha)[::-1].hex()}  t  test\n")
    assert cc.check(str(folder), blocks_path=str(blocks), use_git=False) == 1
    assert "made on 2026-12-16, not on 2026-12-17" in capsys.readouterr().out


def test_a_nist_copy_must_end_on_its_making_day(tmp_path):
    src = next((HERE / "copies").glob("*/nist_days.json"))
    doc = json.loads(src.read_text(encoding="utf-8"))
    p = tmp_path / "2026-12-20" / "nist_days.json"
    p.parent.mkdir()
    p.write_bytes(made_on(src, "2026-12-20", last_day="2026-12-18"))
    with pytest.raises(cc.Bad, match="ends on 2026-12-18, not on 2026-12-20"):
        cc.check_dates(str(p), "2026-12-20/nist_days.json")
    p.write_bytes(made_on(src, "2026-12-20", last_day="2026-12-20"))
    assert cc.check_dates(str(p), "2026-12-20/nist_days.json") is None
    assert doc["format"]


def test_a_nist_copy_made_before_the_days_first_pulse_is_noted(tmp_path):
    """L-A (re-review of c73a1b3): during an outage no copy made that day can hold it; the day before is a note."""
    src = next((HERE / "copies").glob("*/nist_days.json"))
    p = tmp_path / "2026-12-20" / "nist_days.json"
    p.parent.mkdir()
    p.write_bytes(made_on(src, "2026-12-20", last_day="2026-12-19"))
    note = cc.check_dates(str(p), "2026-12-20/nist_days.json")
    assert "the day before it was made" in note and "remake" in note


def test_a_tampered_copy_is_refused(tmp_path, capsys):
    folder, blocks = small_folder(tmp_path)
    f = folder / "2026-12-17" / "curbyq_runs.json"
    data = f.read_bytes()
    i = data.index(b'"index":') + len(b'"index":')
    data = data[:i] + (b"9" if data[i:i + 1] != b"9" else b"8") + data[i + 1:]
    f.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    (folder / "INDEX.txt").write_bytes(f"{sha}  2026-12-17/curbyq_runs.json\n".encode())
    (folder / "2026-12-17" / "curbyq_runs.json.ots").write_bytes(head(sha) + bitcoin(5))
    blocks.write_text(f"5  {'0' * 64}  {bytes.fromhex(sha)[::-1].hex()}  t  test\n")
    assert cc.check(str(folder), blocks_path=str(blocks), use_git=False) == 1
    assert "does not verify" in capsys.readouterr().out


def test_unlisted_files_are_noted(tmp_path, capsys):
    folder, blocks = small_folder(tmp_path)
    (folder / "2026-12-17" / "stray.txt").write_text("x")
    cc.check(str(folder), blocks_path=str(blocks), use_git=False)
    assert "2026-12-17/stray.txt is not listed in INDEX.txt, so it does not count" in capsys.readouterr().out


# ---- what git has committed (M-2) ----

def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    folder, blocks = small_folder(tmp_path)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "copy")
    return folder, blocks


def test_a_committed_copy_counts(repo, capsys):
    folder, blocks = repo
    assert cc.check(str(folder), blocks_path=str(blocks)) == 0
    assert "git: branch" in capsys.readouterr().out


def test_a_proof_never_committed_does_not_count(repo, capsys):
    folder, blocks = repo
    git(folder.parent, "rm", "-q", "--cached", "copies/2026-12-17/curbyq_runs.json.ots")
    git(folder.parent, "commit", "-q", "-m", "drop the proof from git")
    assert (folder / "2026-12-17" / "curbyq_runs.json.ots").exists()
    assert cc.check(str(folder), blocks_path=str(blocks)) == 1
    assert "curbyq_runs.json.ots is not committed" in capsys.readouterr().out


def test_a_proof_hidden_by_skip_worktree_does_not_count(repo, capsys):
    """N-A: garbage committed in place of the proof, the real proof on disk, and the difference hidden from
    git status by --skip-worktree."""
    folder, blocks = repo
    proof = folder / "2026-12-17" / "curbyq_runs.json.ots"
    real = proof.read_bytes()
    proof.write_bytes(b"garbage")
    git(folder.parent, "commit", "-q", "-am", "garbage proof")
    proof.write_bytes(real)
    git(folder.parent, "update-index", "--skip-worktree", "copies/2026-12-17/curbyq_runs.json.ots")
    assert cc.check(str(folder), blocks_path=str(blocks)) == 1
    assert "curbyq_runs.json.ots differs from the commit" in capsys.readouterr().out


def test_git_missing_inside_a_clone_is_a_problem(repo, capsys, monkeypatch):
    """N-B: a clone whose git cannot be run is not reported as checked."""
    folder, blocks = repo
    monkeypatch.setattr(cc, "git", lambda *a: None)
    assert cc.check(str(folder), blocks_path=str(blocks)) == 1
    assert "git refused to check it" in capsys.readouterr().out


def test_without_git_the_ok_does_not_claim_unchanged(tmp_path, capsys):
    folder, blocks = small_folder(tmp_path)
    assert cc.check(str(folder), blocks_path=str(blocks), use_git=False) == 0
    out = capsys.readouterr().out
    assert "unchanged" not in out and "what git has committed was not checked" in out


def test_runs_in_isolated_mode():
    """N-C: `python -I check_copies.py` finds ots_proof.py."""
    import sys
    r = subprocess.run([sys.executable, "-I", str(HERE / "check_copies.py"), "--help"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_a_changed_file_does_not_count(repo, capsys):
    folder, blocks = repo
    with open(folder / "CERTS.txt", "a") as f:
        f.write("# edited\n")
    assert cc.check(str(folder), blocks_path=str(blocks)) == 1
    assert "CERTS.txt differs from the commit" in capsys.readouterr().out


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_a_symlinked_copy_does_not_count(repo, capsys):
    folder, blocks = repo
    f = folder / "2026-12-17" / "curbyq_runs.json"
    outside = folder.parent / "outside.json"
    shutil.move(f, outside)
    f.symlink_to(outside)
    git(folder.parent, "add", "-A")
    git(folder.parent, "commit", "-q", "-m", "symlink")
    assert cc.check(str(folder), blocks_path=str(blocks)) >= 1
    out = capsys.readouterr().out
    assert "mode 120000" in out and "is a symlink" in out


# ---- the project's own folder ----

def test_the_project_copies_folder_checks(capsys):
    assert cc.check(cc.COPIES, unlisted=True) == 0
    out = capsys.readouterr().out
    assert "PROBLEM" not in out
    for name in ("nist_days.json", "curbyq_runs.json"):
        assert name in out
