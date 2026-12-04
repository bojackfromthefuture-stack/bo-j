"""
Lab null test for natural time loops (Section 7 of "A Hybrid Time-Loop Machine"),
as a hardware-ready Qiskit dynamic circuit with a matched control.

Idea
  Teleport one qubit. A "flag" fires on a separate qubit, AFTER the Bell outcomes and
  Bob's record are stored. If any natural loop enforced consistency on the flag (Lloyd's
  rule), histories in which the flag fires would be suppressed and the teleportation
  success rate P(00) would rise above 1/4. Ordinary quantum mechanics predicts exactly 1/4.

Two arms, alternating in 10,000-shot blocks within one job (run_hardware.py)
  A (test)    : flag fires when the Bell outcome is NOT 00  (correlated with failure)
  B (control) : flag fires when two fresh quantum coins are NOT 00  (prob 3/4, uncorrelated)
  Both arms contain identical gates and measurements; only the condition differs.
  Under Lloyd's rule, B multiplies success and failure weights equally -> no effect.
  So the statistic  Delta = P_A(00) - P_B(00)  isolates a loop effect and cancels hardware bias.

Model of a loop effect (for the bound)
  presence x coupling = eps :  P_A(00) = p/(p + (1-p)(1-eps)),   P_B(00) = p,   p = 1/4
  => Delta ~= eps * p(1-p)

Registers
  q0 r  : quantum random number (chooses the description |0> or |1>)
  q1 d  : description
  q2 a  : Alice's half of the Bell pair
  q3 b  : Bob's half (measured FIRST: Bob's "earlier record")
  q4,q5 : coins for the control arm (measured in both arms)
  q6 f  : flag qubit
"""
import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, transpile
from qiskit_aer import AerSimulator
from scipy.stats import norm

P = 0.25

def build(arm):
    q = QuantumRegister(7, "q")
    cr = ClassicalRegister(1, "rng"); cb = ClassicalRegister(1, "bob")
    cda = ClassicalRegister(2, "bell"); ck = ClassicalRegister(2, "coin"); cf = ClassicalRegister(1, "flag")
    qc = QuantumCircuit(q, cr, cb, cda, ck, cf, name=f"null_{arm}")
    r, d, a, b, k1, k2, f = q
    # quantum random choice of description
    qc.h(r); qc.measure(r, cr[0])
    with qc.if_test((cr, 1)):
        qc.x(d)
    # Bell pair, Bob records first
    qc.h(a); qc.cx(a, b)
    qc.measure(b, cb[0])
    # Alice's Bell measurement of (d, a)
    qc.cx(d, a); qc.h(d)
    qc.measure(d, cda[0]); qc.measure(a, cda[1])
    # coins (measured in both arms so the arms are identical)
    qc.h(k1); qc.h(k2); qc.measure(k1, ck[0]); qc.measure(k2, ck[1])
    # every measurement above ends before the flag step, in both arms: without this barrier the compiler may
    # start arm A's conditional (which waits only for the Bell bits) before the coins are measured, giving the
    # arms different timing on hardware (HARDWARE_PLAN_v3 section 2; addendum B, point 1)
    qc.barrier()
    # flag
    reg = cda if arm == "A" else ck
    with qc.if_test((reg, 0)) as else_:
        pass
    with else_:
        qc.x(f)
    qc.measure(f, cf[0])
    return qc

def parse(counts):
    """returns (n, n00, n_bob_match) from Qiskit counts; bit string order: flag coin bell bob rng"""
    n = n00 = match = 0
    for key, c in counts.items():
        flag, coin, bell, bob, rng = key.split()
        n += c
        if bell == "00": n00 += c
        if bob == rng: match += c
    return n, n00, match

def bound(nA, sA, nB, sB, cl=0.95):
    """upper limit on eps = presence x coupling, from the A/B difference"""
    pA, pB = sA / nA, sB / nB
    se = np.sqrt(pA * (1 - pA) / nA + pB * (1 - pB) / nB)
    delta = pA - pB
    eps_ul = (max(delta, 0) + norm.ppf(cl) * se) / (P * (1 - P))
    return delta, se, eps_ul

def shots_for(eps_target, cl=0.95):
    """shots per arm for an expected upper limit eps_target when the truth is zero"""
    z = norm.ppf(cl)
    return int(np.ceil(2 * P * (1 - P) * (z / (eps_target * P * (1 - P))) ** 2))

if __name__ == "__main__":
    from qiskit_ibm_runtime.fake_provider import FakeTorino
    backend = FakeTorino()
    sim = AerSimulator.from_backend(backend)
    shots = 200_000
    res = {}
    for arm in "AB":
        tqc = transpile(build(arm), backend, optimization_level=1, seed_transpiler=7)
        counts = sim.run(tqc, shots=shots, seed_simulator={"A": 1_000_003, "B": 9_000_011}[arm]).result().get_counts()
        res[arm] = parse(counts)
        n, n00, m = res[arm]
        print(f"arm {arm}: P(00) = {n00/n:.4f} ± {np.sqrt(n00/n*(1-n00/n)/n):.4f}   Bob's earlier record matches description: {m/n:.4f}"
              f"   (two-qubit gates after transpiling: {tqc.count_ops().get('cz',0)})")
    (nA, sA, _), (nB, sB, _) = res["A"], res["B"]
    delta, se, ul = bound(nA, sA, nB, sB)
    print(f"Delta = P_A - P_B = {delta:+.5f} ± {se:.5f}  ->  95% upper limit on presence x coupling: {ul:.2e}")
    # what a real loop effect would look like at the same statistics
    for eps in [0.01, 0.003]:
        pA = P / (P + (1 - P) * (1 - eps))
        print(f"  a loop with eps={eps}: P_A(00) would be {pA:.4f}, Delta = {pA-P:+.5f} ({(pA-P)/se:.1f} sigma at this sample size)")
    print("shots per arm for an expected 95% upper limit of:")
    for e in [1e-2, 1e-3, 3e-4, 1e-4, 1e-5]:
        print(f"  eps < {e:g}: {shots_for(e):.2e} shots per arm")
