"""
Database receiver ("inbox") for a post-selecting future: convention + analysis.

CONVENTION v1 (fixed before any data are examined)
  For a public randomness archive SOURCE (e.g. "NIST-beacon-2.0/chain2", "CURBy-Q") and pulse index i,
  the target bits are  T(i) = the 512 bits of  SHA-512( SALT || "|" || SOURCE || "|" || str(i) ), MSB first.
  A future sender who can enforce consistency (Lloyd's rule) is invited to make the pulse's 512-bit
  output equal T(i). Under ordinary quantum mechanics each output bit matches its target with
  probability exactly 1/2, independently.
  SALT = "ENTANGLEMENT-TIME-CAPSULE/v1"

WHY OLD PULSES COUNT
  A sender acts after reading this convention. Under Lloyd's rule the age of a quantum-random record does
  not matter, only that it is readable; so pulses created before publication are valid inboxes too.

CONTROLS
  Fresh random salts generated at analysis time and never published. No future sender can target them,
  so their match rates form the null distribution for this exact dataset.

USAGE
  python database_inbox.py simulate                 # check the statistics on synthetic pulses
  python database_inbox.py nist CHAIN FIRST LAST     # small ranges only; fetch_beacon.py is the robust downloader
  python database_inbox.py file pulses.jsonl SOURCE  # test pulses saved one JSON per line with pulseIndex, outputValue
"""
import hashlib, json, os, sys
import numpy as np
from scipy.stats import binom, norm

SALT = "ENTANGLEMENT-TIME-CAPSULE/v1"

def target_bits(source, index, salt=SALT):
    h = hashlib.sha512(f"{salt}|{source}|{index}".encode()).digest()
    return np.unpackbits(np.frombuffer(h, dtype=np.uint8))

def output_bits(hexvalue):
    raw = bytes.fromhex(hexvalue)
    if len(raw) != 64:
        raise ValueError(f"an output must be 512 bits (64 bytes); got {len(raw)} bytes")
    return np.unpackbits(np.frombuffer(raw, dtype=np.uint8))

def matches(pulses, source, salt=SALT):
    idx = [i for i, _ in pulses]
    if len(set(idx)) != len(idx):
        raise ValueError("duplicate pulse indices in the data; each pulse must be scored once")
    m = n = 0
    for idx, hexv in pulses:
        o = output_bits(hexv); t = target_bits(source, idx, salt)
        m += int(np.sum(o == t)); n += o.size
    return m, n

def analyse(pulses, source, n_controls=200):
    m, n = matches(pulses, source)
    p_exact = binom.sf(m - 1, n, 0.5)                     # one-sided: more matches than chance
    z = (m - n / 2) / np.sqrt(n / 4)
    ctrl = []
    for _ in range(n_controls):
        s = os.urandom(16).hex()                          # unpublished, never stored
        cm, _ = matches(pulses, source, salt=s)
        ctrl.append((cm - n / 2) / np.sqrt(n / 4))
    ctrl = np.array(ctrl)
    rank = (np.sum(ctrl >= z) + 1) / (n_controls + 1)
    u_min = 5 / np.sqrt(n)                                # sender usage fraction detectable at 5 sigma (e ~ 0)
    u95 = (max(z, 0) + 1.645) / np.sqrt(n)                # convention v1 section 6: 95% one-sided upper limit
    return dict(bits=n, matches=m, rate=m / n, z=z, p_binomial=p_exact, control_z_mean=ctrl.mean(),
                control_z_sd=ctrl.std(ddof=1), control_rank_p=rank, detectable_usage_fraction=u_min, u95=u95)

def report(r, label):
    print(f"[{label}] bits {r['bits']:,}  match rate {r['rate']:.6f}  z = {r['z']:+.2f}  "
          f"binomial p = {r['p_binomial']:.3g}  controls z = {r['control_z_mean']:+.2f} ± {r['control_z_sd']:.2f}  "
          f"rank p = {r['control_rank_p']:.3f}  95% limit u < {r['u95']:.1e}  (5-sigma sensitivity: sender using >= {r['detectable_usage_fraction']:.1e} of bits)")

def simulate(n_pulses=20000, usage=0.0, bit_error=0.0, seed=1):
    rng = np.random.default_rng(seed); source = "SIMULATED"; pulses = []
    for i in range(n_pulses):
        o = rng.integers(0, 2, 512, dtype=np.uint8)
        if usage > 0:
            t = target_bits(source, i)
            use = rng.random(512) < usage
            flip = rng.random(512) < bit_error
            o = np.where(use, np.where(flip, 1 - t, t), o).astype(np.uint8)
        pulses.append((i, np.packbits(o).tobytes().hex()))
    return pulses, source

def fetch_nist(chain, first, last):
    import urllib.request, time
    out = []
    for i in range(first, last + 1):
        url = f"https://beacon.nist.gov/beacon/2.0/chain/{chain}/pulse/{i}"
        with urllib.request.urlopen(url, timeout=20) as f:
            p = json.load(f)["pulse"]
        if p.get("chainIndex") != chain or p.get("pulseIndex") != i:
            raise ValueError(f"asked for chain {chain} pulse {i}, got {p.get('chainIndex')}/{p.get('pulseIndex')}")
        out.append((p["pulseIndex"], p["outputValue"])); time.sleep(0.2)
    return out

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "simulate"
    if mode == "simulate":
        for usage in [0.0, 0.001, 0.005]:
            pulses, src = simulate(usage=usage)
            report(analyse(pulses, src, n_controls=100), f"simulated, sender usage {usage}")
    elif mode == "nist":
        chain, first, last = map(int, sys.argv[2:5])
        report(analyse(fetch_nist(chain, first, last), f"NIST-beacon-2.0/chain{chain}"), "NIST")
    elif mode == "file":
        path, source = sys.argv[2], sys.argv[3]
        with open(path) as f:
            recs = [json.loads(l) for l in f if l.strip()]
        pulses = [(int(r["pulseIndex"]), r["outputValue"]) for r in recs]
        report(analyse(pulses, source), source)
