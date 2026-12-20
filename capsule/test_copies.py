"""check_copies.py: INDEX.txt, the completed proofs and the copies in capsule/copies/."""
import hashlib
import pathlib
import shutil

import pytest

import check_copies as cc

HERE = pathlib.Path(__file__).resolve().parent
NOTE_A_PROOF = HERE / "timestamps" / "NIST_NOTE_v1_A.txt.ots"
NOTE_A_SHA = "9914dfa8b353bb40310bf00e3d411a794bb7d5f1c0f678dd5b75ffd94bfd7834"
SHA = "a" * 64


def write_index(tmp_path, text):
    p = tmp_path / "INDEX.txt"
    p.write_bytes(text.encode())
    return p


@pytest.mark.parametrize("line, match", [
    (f"{SHA} 2026-12-18/nist_days.json", "is not"),                      # one space
    (f"{SHA.upper()}  2026-12-18/nist_days.json", "is not"),             # upper case
    (f"{SHA}  ../nist_days.json", "not a copy inside"),
    (f"{SHA}  2026-12-18/../nist_days.json", "not a copy inside"),
    (f"{SHA}  /tmp/nist_days.json", "is not"),
    (f"{SHA}  CERTS.txt", "not a copy inside"),
    (f"{SHA}  2026-12-18/notes.txt", "is not one of"),
    (f"{SHA}  2026-12-18\\nist_days.json", "is not"),
])
def test_index_lines_refused(tmp_path, line, match):
    with pytest.raises(cc.Bad, match=match):
        cc.read_index(write_index(tmp_path, f"# comment\n{line}\n"))


def test_index_refuses_duplicates_and_cr(tmp_path):
    with pytest.raises(cc.Bad, match="listed twice"):
        cc.read_index(write_index(tmp_path, f"{SHA}  a/nist_days.json\n{'b' * 64}  a/nist_days.json\n"))
    with pytest.raises(cc.Bad, match="CR line ends"):
        cc.read_index(write_index(tmp_path, f"{SHA}  a/nist_days.json\r\n"))


def test_index_reads_entries(tmp_path):
    p = write_index(tmp_path, f"# c\n\n{SHA}  2026-12-18/nist_days.json\n{'b' * 64}  2026-12-18/curbyq_runs.json\n")
    assert cc.read_index(p) == [(SHA, "2026-12-18/nist_days.json"), ("b" * 64, "2026-12-18/curbyq_runs.json")]


def test_proof_blocks_on_a_real_completed_proof():
    data = NOTE_A_PROOF.read_bytes()
    assert cc.proof_blocks(data, NOTE_A_SHA) == [980711, 980715, 980710]
    assert len(cc.proof_calendars(data)) >= 2
    with pytest.raises(cc.Bad, match="not of this file"):
        cc.proof_blocks(data, SHA)


def test_proof_blocks_refuses_pending_and_damaged_proofs():
    head = cc.MAGIC + bytes([1, 0x08]) + bytes.fromhex(NOTE_A_SHA)
    with pytest.raises(cc.Bad, match="not complete"):
        cc.proof_blocks(head + b"\xf0\x00", NOTE_A_SHA)
    with pytest.raises(cc.Bad, match="truncated"):
        cc.proof_blocks(head + cc.BITCOIN, NOTE_A_SHA)
    with pytest.raises(cc.Bad, match="not an OpenTimestamps proof"):
        cc.proof_blocks(b"x" + head[1:], NOTE_A_SHA)
    with pytest.raises(cc.Bad, match="version-1 proof of a SHA-256"):
        cc.proof_blocks(cc.MAGIC + bytes([1, 0x02]) + bytes(32), NOTE_A_SHA)


def test_the_project_copies_folder_checks(capsys):
    assert cc.check(cc.COPIES, unlisted=True) == 0
    out = capsys.readouterr().out
    assert "PROBLEM" not in out
    for name in ("nist_days.json", "curbyq_runs.json"):
        assert name in out


def small_folder(tmp_path, with_proof=True, sha=None):
    """A copies folder holding the project's CURBy-Q copy, listed with the given SHA-256 and a proof."""
    folder = tmp_path / "copies"
    (folder / "x").mkdir(parents=True)
    shutil.copy(HERE / "copies" / "CERTS.txt", folder / "CERTS.txt")
    src = HERE / "copies" / "2026-12-18" / "curbyq_runs.json"
    shutil.copy(src, folder / "x" / "curbyq_runs.json")
    real = hashlib.sha256(src.read_bytes()).hexdigest()
    (folder / "INDEX.txt").write_bytes(f"{sha or real}  x/curbyq_runs.json\n".encode())
    if with_proof:   # a proof of this file's SHA-256, built from the real note A proof's tail
        tail = NOTE_A_PROOF.read_bytes()[len(cc.MAGIC) + 34:]
        (folder / "x" / "curbyq_runs.json.ots").write_bytes(cc.MAGIC + bytes([1, 0x08]) + bytes.fromhex(real) + tail)
    return folder


def test_a_listed_copy_with_its_proof_counts(tmp_path, capsys):
    assert cc.check(str(small_folder(tmp_path))) == 0
    assert "OK: all 1 copies INDEX.txt lists count" in capsys.readouterr().out


@pytest.mark.parametrize("kwargs, match", [
    ({"with_proof": False}, "its completed proof, is missing"),
    ({"sha": "c" * 64}, "not the one INDEX.txt gives"),
])
def test_a_listed_copy_that_does_not_count(tmp_path, capsys, kwargs, match):
    assert cc.check(str(small_folder(tmp_path, **kwargs))) == 1
    assert match in capsys.readouterr().out


def test_a_tampered_copy_is_refused(tmp_path, capsys):
    folder = small_folder(tmp_path)
    f = folder / "x" / "curbyq_runs.json"
    data = f.read_bytes()
    i = data.index(b'"index":') + len(b'"index":')
    f.write_bytes(data[:i] + (b"9" if data[i:i + 1] != b"9" else b"8") + data[i + 1:])
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    (folder / "INDEX.txt").write_bytes(f"{sha}  x/curbyq_runs.json\n".encode())
    proof = folder / "x" / "curbyq_runs.json.ots"
    old = proof.read_bytes()
    proof.write_bytes(old[:len(cc.MAGIC) + 2] + bytes.fromhex(sha) + old[len(cc.MAGIC) + 34:])
    assert cc.check(str(folder)) == 1
    assert "does not verify" in capsys.readouterr().out


def test_unlisted_files_are_noted(tmp_path, capsys):
    folder = small_folder(tmp_path)
    (folder / "x" / "stray.txt").write_text("x")
    cc.check(str(folder))
    assert "x/stray.txt is not listed in INDEX.txt, so it does not count" in capsys.readouterr().out
