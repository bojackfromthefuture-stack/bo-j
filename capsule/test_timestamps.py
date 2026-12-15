"""Each OpenTimestamps proof in timestamps/ commits to the SHA-256 of the file it names. Standard library only."""
import hashlib
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
PROOFS = {
    "CONVENTION_v1.txt.ots": "CONVENTION_v1.txt",
    "CONVENTION_v2.txt.ots": "CONVENTION_v2.txt",
    "CONVENTION_v3.txt.ots": "CONVENTION_v3.txt",
    "SCHEDULE_v2.txt.ots": "SCHEDULE_v2.txt",
    "CURBY_NOTE_v1.txt.ots": "CURBY_NOTE_v1.txt",
    "CURBY_NOTE_v1_A.txt.ots": "CURBY_NOTE_v1_A.txt",
    "CURBY_NOTE_v1_B.txt.ots": "CURBY_NOTE_v1_B.txt",
    "letter_MANIFEST.txt.ots": "letter/MANIFEST.txt",
}


def test_every_proof_commits_to_its_file():
    folder = HERE / "timestamps"
    assert sorted(p.name for p in folder.glob("*.ots")) == sorted(PROOFS)
    for proof, target in PROOFS.items():
        data = (folder / proof).read_bytes()
        assert data.startswith(MAGIC), proof
        assert data[len(MAGIC)] == 1, proof                     # format version 1
        assert data[len(MAGIC) + 1] == 0x08, proof              # file hash is SHA-256
        digest = data[len(MAGIC) + 2:len(MAGIC) + 34].hex()
        assert digest == hashlib.sha256((HERE / target).read_bytes()).hexdigest(), proof


def test_readme_lists_the_same_fingerprints():
    readme = (HERE / "timestamps" / "README.md").read_text(encoding="utf-8")
    for target in PROOFS.values():
        assert hashlib.sha256((HERE / target).read_bytes()).hexdigest() in readme, target


def test_every_proof_is_anchored_in_block_980149():
    # the attestation tag of BitcoinBlockHeaderAttestation, followed by its payload (varint length, varint height)
    tag = bytes.fromhex("0588960d73d71901")
    height = bytes([0xb5, 0xe9, 0x3b])          # 980149 as an unsigned LEB128 varint
    for proof in PROOFS:
        data = (HERE / "timestamps" / proof).read_bytes()
        i = data.find(tag)
        assert i > 0, proof
        assert data[i + 8] == len(height) and data[i + 9:i + 12] == height, proof
