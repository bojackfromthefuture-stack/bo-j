"""
10-qubit circuit for the time-loop event of Section 7 of "A Hybrid Time-Loop Machine",
as a hardware-ready Qiskit circuit. It measures a return probability with ordinary quantum
mechanics: the same number Lloyd's post-selection rule would give a loop, |Tr K|^2/d^2. It
cannot test whether nature post-selects. The two halves are never coupled and no message is sent,
so this is not a wormhole-teleportation experiment.

Qubits
  0-3 : disordered Ising chain (the chaotic "bulk")
  4-7 : partners, Bell-paired with the chain  (infinite-temperature thermofield double)
  8   : description qubit
  9   : its partner

One run
  1. Bell-pair (chain_i, partner_i) and (description, partner)
  2. evolve the chain for time k*t   (second-order Trotter, step DT)
  3. apply NOT^k to the description qubit
  4. undo the Bell pairs
  5. measure all 10 qubits; the run "succeeds" if all read 0

Ideal success probability:  |Tr U(kt)/16|^2 * |Tr X^k / 2|^2
  k = 1 : exactly 0, because Tr X = 0  (the "grandfather" version: a trace identity)
  k = 2 : |Tr U(2t)|^2/16^2, the chain's spectral form factor; long-time average 1/16 (4 bits)

Usage
  python ten_qubit_loop_experiment.py            # simulate (ideal, Trotter, noisy)
  build_circuit(k, t, measure=True)              # circuit to send to hardware
"""
import numpy as np
from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, depolarizing_error

# ---------------- model parameters (fixed seed, so runs are reproducible) ----------------
J, HX = 1.0, 0.9045
rng = np.random.default_rng(2026)
HZ = 0.809 + 0.3 * rng.uniform(-1, 1, 4)        # disordered longitudinal field
DT = 0.25                                       # Trotter step
CHAIN, PART, DESC, DPART = [0, 1, 2, 3], [4, 5, 6, 7], 8, 9

def trotter_step(qc, dt):
    """second-order step: half single-qubit fields, ZZ couplings, half fields"""
    for i, q in enumerate(CHAIN):
        qc.rz(2 * HZ[i] * dt / 2, q); qc.rx(2 * HX * dt / 2, q)
    for a, b in zip(CHAIN[:-1], CHAIN[1:]):
        qc.cx(a, b); qc.rz(2 * J * dt, b); qc.cx(a, b)
    for i, q in enumerate(CHAIN):
        qc.rx(2 * HX * dt / 2, q); qc.rz(2 * HZ[i] * dt / 2, q)

def build_circuit(k, t, measure=False):
    qc = QuantumCircuit(10, 10 if measure else 0)
    pairs = list(zip(CHAIN, PART)) + [(DESC, DPART)]
    for a, b in pairs:
        qc.h(a); qc.cx(a, b)
    steps = int(round(k * t / DT))
    for _ in range(steps):
        trotter_step(qc, DT)
    for _ in range(k):
        qc.x(DESC)
    for a, b in pairs:
        qc.cx(a, b); qc.h(a)
    if measure:
        qc.measure(range(10), range(10))
    return qc

# ---------------- exact reference (numpy) ----------------
def chain_hamiltonian():
    I = np.eye(2); X = np.array([[0, 1], [1, 0]]); Z = np.diag([1, -1])
    def op(single, site):
        m = np.array([[1.0]])
        for s in range(4):
            m = np.kron(m, single if s == site else I)
        return m
    H = sum(J * op(Z, i) @ op(Z, i + 1) for i in range(3))
    H = H + sum(HX * op(X, i) + HZ[i] * op(Z, i) for i in range(4))
    return H

def exact_success(k, t):
    E = np.linalg.eigvalsh(chain_hamiltonian())
    trU = np.sum(np.exp(-1j * E * k * t))
    trXk = 0 if k % 2 else 2
    return abs(trU / 16) ** 2 * abs(trXk / 2) ** 2

def simulate(k, t, p2=0.0):
    """success probability from a density-matrix simulation with depolarizing gate noise
    (two-qubit error p2 on every CX, p2/10 on single-qubit gates)"""
    qc = build_circuit(k, t)
    qc.save_density_matrix()
    if p2 > 0:
        nm = NoiseModel()
        nm.add_all_qubit_quantum_error(depolarizing_error(p2, 2), ["cx"])
        nm.add_all_qubit_quantum_error(depolarizing_error(p2 / 10, 1), ["h", "x", "rz", "rx"])
        sim = AerSimulator(method="density_matrix", noise_model=nm)
    else:
        sim = AerSimulator(method="density_matrix")
    res = sim.run(transpile(qc, sim, optimization_level=0)).result()
    rho = np.asarray(res.data(0)["density_matrix"])
    return float(np.real(rho[0, 0]))

def set_disorder(seed):
    """draw a new disorder realisation of the longitudinal fields (the shape of the
    success curve only appears after averaging over many realisations)"""
    global HZ
    r = np.random.default_rng(seed)
    HZ = 0.809 + 0.3 * r.uniform(-1, 1, 4)

def floquet_success_numpy(k, t):
    """independent check: build the same Trotter step as a 16x16 matrix in numpy"""
    from scipy.linalg import expm
    I = np.eye(2); X = np.array([[0, 1], [1, 0]]); Z = np.diag([1., -1])
    def op(single, site):
        m = np.array([[1.0]])
        for s in range(4):
            m = np.kron(m, single if s == site else I)
        return m
    half = np.eye(16, dtype=complex)
    for i in range(4):  # rz then rx on each qubit (they act on different qubits, order within a qubit matters)
        half = expm(-1j * HX * DT / 2 * op(X, i)) @ expm(-1j * HZ[i] * DT / 2 * op(Z, i)) @ half
    zz = np.eye(16, dtype=complex)
    for i in range(3):
        zz = expm(-1j * J * DT * op(Z, i) @ op(Z, i + 1)) @ zz
    half2 = np.eye(16, dtype=complex)
    for i in range(4):
        half2 = expm(-1j * HZ[i] * DT / 2 * op(Z, i)) @ expm(-1j * HX * DT / 2 * op(X, i)) @ half2
    step = half2 @ zz @ half
    U = np.linalg.matrix_power(step, int(round(k * t / DT)))
    return abs(np.trace(U) / 16) ** 2 * (0 if k % 2 else 1)

def run_shots(k, t, shots, p2=0.005, seed=None):
    """sample like hardware: returns (successes, shots)"""
    qc = build_circuit(k, t, measure=True)
    nm = NoiseModel()
    nm.add_all_qubit_quantum_error(depolarizing_error(p2, 2), ["cx"])
    nm.add_all_qubit_quantum_error(depolarizing_error(p2 / 10, 1), ["h", "x", "rz", "rx"])
    sim = AerSimulator(noise_model=nm, seed_simulator=seed)
    counts = sim.run(transpile(qc, sim, optimization_level=0), shots=shots).result().get_counts()
    return counts.get("0" * 10, 0), shots

if __name__ == "__main__":
    E = np.linalg.eigvalsh(chain_hamiltonian())
    gaps = np.diff(np.sort(E))
    print("chain spectrum: 16 levels, min gap %.3g (non-degenerate: %s)" % (gaps.min(), gaps.min() > 1e-9))
    ts = np.linspace(0, 400, 40001)
    sff = [exact_success(2, t) for t in ts[::10]]
    print("long-time average of 2-winding success (exact): %.5f   (1/16 = %.5f)" % (np.mean(sff[100:]), 1 / 16))
    print("\n t  | k=1 exact | k=2 exact | k=2 Trotter | k=2 noisy 0.5% | k=2 noisy 0.1% | k=1 noisy 0.5%")
    for t in [0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 16]:
        row = (t, exact_success(1, t), exact_success(2, t), simulate(2, t), simulate(2, t, 0.005),
               simulate(2, t, 0.001), simulate(1, t, 0.005))
        print(" %-4g| %.2e | %.3e | %.3e | %.3e | %.3e | %.2e" % row)
