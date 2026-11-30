"""
Entanglement time capsule: explicit simulation of the receiver under three rules.

One slot:
  t0 (us)     : make |Phi+>_{B F}; measure B in Z -> record r (the inbox)
  storage     : F passes a depolarizing memory channel  rho -> (1-g) rho + g I/2
  t1 (future) : sender encodes message bit m in qubit M, Bell-measures (M, F) -> outcome o
                flag fires on o != 00 and acts on a loop qubit (NOT, misfire probability p)
Rules simulated here
  standard QM : outcomes by the Born rule, nothing renormalised
  Lloyd       : each history weighted by |Tr K|^2/4 of the loop operator, then renormalised
  (Deutsch's rule is simulated explicitly in review_checks.py.)
Note (v2, after review): because B is measured at once, F is just a classical copy |r> of the inbox bit;
review_checks.py shows a Bell pair, a classical copy and a dephased pair give identical results.
"""
import numpy as np, itertools
rng = np.random.default_rng(2027)

I2 = np.eye(2); X = np.array([[0, 1], [1, 0]]); Z = np.diag([1., -1]); Y = np.array([[0, -1j], [1j, 0]])
PAULI = [I2, X, Z, X @ Z]          # Bell outcome o -> Bob's correction sigma_o (o=0 is "00")
phi = np.array([1, 0, 0, 1]) / np.sqrt(2)

def depol(rho, g):  # on a single qubit
    return (1 - g) * rho + g * np.trace(rho) * I2 / 2

def slot_joint(m_state, g, p, rule, presence=1.0):
    """joint distribution P(r, m-outcome-agnostic) returned as dict {r: prob}, plus diagnostic of the flag.
    m_state: 2x2 density matrix of the sender's message qubit."""
    # joint state B,F after storage: apply depolarizing to F
    rhoBF = np.outer(phi, phi.conj())
    # depolarize F (second qubit)
    rhoBF = (1 - g) * rhoBF + g * np.kron(np.einsum('ajbj->ab', rhoBF.reshape(2, 2, 2, 2)), I2 / 2)
    # three-qubit state M (x) B (x) F, Bell measurement on (M, F)
    rho = np.kron(m_state, rhoBF)
    # reorder to M F B
    rho = rho.reshape(2, 2, 2, 2, 2, 2).transpose(0, 2, 1, 3, 5, 4).reshape(8, 8)
    bell = [np.kron(I2, s) @ phi for s in PAULI]   # |Phi_o> = (1 (x) sigma_o)|Phi+>
    out = {0: 0.0, 1: 0.0}; wsum = 0.0
    for o, b in enumerate(bell):
        Pm = np.kron(np.outer(b, b.conj()), I2)
        post = Pm @ rho @ Pm
        prob = np.trace(post).real
        # partial trace over M,F (first 4-dim block)
        rB = np.einsum('aiaj->ij', post.reshape(4, 2, 4, 2))
        rB = rB / prob if prob > 1e-15 else rB
        if rule == "lloyd":
            w_loop = 1.0 if o == 0 else p        # flag NOT with misfire p: sum |Tr K|^2/4
            w = presence * w_loop + (1 - presence) * 1.0
        else:
            w = 1.0
        for r in (0, 1):
            out[r] += w * prob * rB[r, r].real
        wsum += w * prob
    return {r: out[r] / wsum for r in out}

def ket(b): v = np.zeros(2); v[b] = 1; return np.outer(v, v)

print("=== 1. No-signalling check: standard QM gives P(r=0) = 1/2 whatever the future sends (an exact identity) ===")
worst = 0
for trial in range(2000):
    a = rng.normal(size=2) + 1j * rng.normal(size=2); a /= np.linalg.norm(a)
    msg = np.outer(a, a.conj()); g = rng.uniform(0, 1)
    d = slot_joint(msg, g, 0.0, "standard")
    worst = max(worst, abs(d[0] - 0.5))
print(f"  max |P(r=0) - 1/2| over 2000 random future messages and memory noise: {worst:.1e}")

print("\n=== 2. Lloyd's rule: inbox matches the message ===")
print("  g (memory)  p (misfire)  simulated P(r=m)   formula [(1+p) - (g/2)(1-p)]/(1+3p)")
for g in [0, 0.01, 0.1, 0.3]:
    for p in [0, 1e-4, 1e-2]:
        sim = 0.5 * (slot_joint(ket(0), g, p, "lloyd")[0] + slot_joint(ket(1), g, p, "lloyd")[1])
        formula = ((1 + p) - (g / 2) * (1 - p)) / (1 + 3 * p)
        print(f"  {g:<11} {p:<12} {sim:.6f}           {formula:.6f}")

print("\n=== 3. Loop presence f (the future machine only sometimes works) ===")
for f in [1.0, 0.99, 0.9, 0.5, 0.1]:
    sim = 0.5 * (slot_joint(ket(0), 0.01, 1e-4, "lloyd", f)[0] + slot_joint(ket(1), 0.01, 1e-4, "lloyd", f)[1])
    print(f"  presence {f:<5}: P(r=m) = {sim:.4f}")

print("\n=== 4. Paradox filtering: the sender's message depends on what we read ===")
def protocol(policy, g, p):
    """policy(r) -> m. Lloyd weight over joint histories (r, o) with m = policy(r)."""
    weights = {}; tot = 0
    for r in (0, 1):
        m = policy(r)
        # P(r and o | m): compute from slot model with message m, then condition on r
        rhoBF = np.outer(phi, phi.conj())
        rhoBF = (1 - g) * rhoBF + g * np.kron(np.einsum('ajbj->ab', rhoBF.reshape(2, 2, 2, 2)), I2 / 2)
        rho = np.kron(ket(m), rhoBF).reshape(2, 2, 2, 2, 2, 2).transpose(0, 2, 1, 3, 5, 4).reshape(8, 8)
        for o, s in enumerate(PAULI):
            b = np.kron(I2, s) @ phi
            Pm = np.kron(np.outer(b, b.conj()), ket(r))
            prob = np.trace(Pm @ rho @ Pm).real
            w = (1.0 if o == 0 else p) * prob
            weights[(r, o)] = w; tot += w
    pr = {r: sum(weights[(r, o)] for o in range(4)) / tot for r in (0, 1)}
    pfail = sum(weights[(r, o)] for r in (0, 1) for o in (1, 2, 3)) / tot
    return pr, pfail
for name, pol in [("faithful beacon (always send 1)", lambda r: 1), ("copy what we read (bootstrap)", lambda r: r),
                  ("send the opposite of what we read (paradox)", lambda r: 1 - r)]:
    for g, p in [(0.0, 1e-4), (0.01, 1e-4)]:
        pr, pf = protocol(pol, g, p)
        print(f"  {name:44s} g={g:<5} p={p}: P(r=1)={pr[1]:.4f}, share of history carried by misfires/failures {pf:.4f}")

print("\n=== 5. Capacity per slot (binary symmetric channel) and slots needed to detect a beacon ===")
from scipy.stats import binom, norm
def h(x): return 0 if x in (0, 1) else -x * np.log2(x) - (1 - x) * np.log2(1 - x)
for g, p in [(0.0, 1e-4), (0.02, 1e-4), (0.2, 1e-3), (0.5, 1e-2)]:
    e = 1 - ((1 + p) - (g / 2) * (1 - p)) / (1 + 3 * p)
    # slots for a 5-sigma one-sided detection of match-rate 1-e against 1/2 with 50% power
    # (normal approximation; the exact binomial counts, slightly fewer, are in review_checks.py)
    n = int(np.ceil((5 * 0.5 / (0.5 - e)) ** 2))
    print(f"  g={g:<5} p={p:<6}: bit error {e:.4f}, capacity {1-h(e):.3f} bits/slot, ~{n} slots for a 5-sigma beacon (normal approx.)")
