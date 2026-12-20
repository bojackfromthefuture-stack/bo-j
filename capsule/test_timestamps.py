"""Each OpenTimestamps proof in timestamps/ commits to the SHA-256 of the file it names. Standard library only."""
import hashlib
import pathlib

import ots_proof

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
    "NIST_NOTE_v1.txt.ots": "NIST_NOTE_v1.txt",
    "NIST_NOTE_v1_A.txt.ots": "NIST_NOTE_v1_A.txt",
}
BLOCKS = {proof: [980149] for proof in PROOFS}   # the Bitcoin blocks the proof's completed attestations name, in order
BLOCKS["NIST_NOTE_v1.txt.ots"] = [980577]
BLOCKS["NIST_NOTE_v1_A.txt.ots"] = [980711, 980715, 980710]


def varint(n):
    """n as an unsigned LEB128 varint, as OpenTimestamps writes a block height."""
    out = bytearray()
    while True:
        b, n = n & 0x7f, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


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


def test_every_proof_is_anchored_in_its_block():
    # the attestation tag of BitcoinBlockHeaderAttestation, followed by its payload (varint length, varint height)
    tag = bytes.fromhex("0588960d73d71901")
    assert varint(980149) == bytes([0xb5, 0xe9, 0x3b])
    for proof in PROOFS:
        data = (HERE / "timestamps" / proof).read_bytes()
        found, i = [], data.find(tag)
        while i != -1:
            n = data[i + 8]
            found.append(data[i + 9:i + 9 + n])
            i = data.find(tag, i + 1)
        assert found == [varint(h) for h in BLOCKS[proof]], proof


def test_every_proof_replays_to_the_merkle_roots_in_blocks_txt():
    """Replayed operation by operation, each proof commits its file's SHA-256 to the Merkle root that
    timestamps/BLOCKS.txt records for each block it names."""
    blocks = ots_proof.read_blocks(HERE / "timestamps" / "BLOCKS.txt")
    used = set()
    for proof, target in PROOFS.items():
        sha = hashlib.sha256((HERE / target).read_bytes()).hexdigest()
        heights = ots_proof.bitcoin_roots((HERE / "timestamps" / proof).read_bytes(), sha, blocks)
        assert heights == BLOCKS[proof], proof
        used.update(heights)
    assert used
