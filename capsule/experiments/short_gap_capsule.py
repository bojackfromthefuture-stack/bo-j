"""
Short-gap entanglement time capsule on current hardware (Qiskit dynamic circuits).

One shot = one slot:
  1. Bell pair (B, F). B is measured at once: the INBOX bit r.
  2. F is stored for a gap T (a plain delay; the hardware plan keeps dynamical decoupling off in both arms).
  3. "Future" step: a quantum random bit m is drawn and written into M; Bell measurement of (M, F) -> o.
  4. Flag: arm A fires when o != 00 (correlated with failure); arm B fires on two fresh coins != 00.
Statistics
  primary   : P_A(o=00) - P_B(o=00)              (fundamental post-selection would raise arm A)
  secondary : match(r, m) in arm A vs arm B      (would rise above 1/2 in arm A)
  calibration: match(r, m | o=00), post-selected BY HAND = 1 - g/2  -> measures the memory channel g(T)
Ordinary QM: primary = 0, secondary = 1/2 in both arms. Lloyd's rule with natural coupling eps:
  primary ~ (3/16) eps,  secondary ~ 1/2 + eps (1-g)/8.
"""
import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, transpile
from qiskit_aer import AerSimulator

def build(arm, gap_us):
    q = QuantumRegister(7, "q")
    c_in = ClassicalRegister(1, "inbox"); c_m = ClassicalRegister(1, "msg"); c_o = ClassicalRegister(2, "bell")
    c_k = ClassicalRegister(2, "coin"); c_f = ClassicalRegister(1, "flag")
    qc = QuantumCircuit(q, c_in, c_m, c_o, c_k, c_f, name=f"capsule_{arm}_{gap_us}us")
    B, F, R, M, K1, K2, FL = q
    qc.h(B); qc.cx(B, F)
    qc.measure(B, c_in[0])                      # the inbox, written first
    if gap_us > 0:
        qc.delay(gap_us, F, unit="us")          # storage of the far half
    qc.barrier()
    qc.h(R); qc.measure(R, c_m[0])              # the future's message, from a quantum RNG
    with qc.if_test((c_m, 1)):
        qc.x(M)
    qc.cx(M, F); qc.h(M)
    qc.measure(M, c_o[0]); qc.measure(F, c_o[1])
    qc.h(K1); qc.h(K2); qc.measure(K1, c_k[0]); qc.measure(K2, c_k[1])
    qc.barrier()                                # all measurements end before the flag step, in both arms (addendum B)
    reg = c_o if arm == "A" else c_k
    with qc.if_test((reg, 0)) as else_:
        pass
    with else_:
        qc.x(FL)
    qc.measure(FL, c_f[0])
    return qc

def analyse(counts):
    n = n00 = match = n00_match = 0
    for key, c in counts.items():
        flag, coin, bell, msg, inbox = key.split()
        n += c
        if bell == "00":
            n00 += c
            if inbox == msg: n00_match += c
        if inbox == msg: match += c
    return dict(n=n, p00=n00 / n, match=match / n, cal=n00_match / max(n00, 1), n00=n00)

if __name__ == "__main__":
    from qiskit_ibm_runtime.fake_provider import FakeTorino
    backend = FakeTorino(); sim = AerSimulator.from_backend(backend)
    shots = 100_000
    print("gap   | arm | P(o=00)          | inbox matches message | hand-post-selected match (calibration) -> memory g")
    for gap in [0, 20, 100, 300]:
        res = {}
        for arm, seed in [("A", 1_000_000 + gap), ("B", 7_000_000 + gap)]:
            tq = transpile(build(arm, gap), backend, optimization_level=1, seed_transpiler=5)
            res[arm] = analyse(sim.run(tq, shots=shots, seed_simulator=seed).result().get_counts())
            r = res[arm]
            g = 2 * (1 - r["cal"])
            print(f"{gap:>4}us |  {arm}  | {r['p00']:.4f} ± {np.sqrt(r['p00']*(1-r['p00'])/shots):.4f} | "
                  f"{r['match']:.4f} ± {np.sqrt(0.25/shots):.4f}       | {r['cal']:.4f} -> g = {g:.3f}")
        d = res["A"]["p00"] - res["B"]["p00"]
        se = np.sqrt(sum(res[a]["p00"] * (1 - res[a]["p00"]) for a in "AB") / shots)
        dm = res["A"]["match"] - res["B"]["match"]
        print(f"        Delta P(00) = {d:+.4f} ± {se:.4f};  Delta match = {dm:+.4f} ± {np.sqrt(0.5/shots):.4f}")
