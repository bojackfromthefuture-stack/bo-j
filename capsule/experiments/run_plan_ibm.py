"""
Run plan for the 10-qubit time-loop experiment on an IBM Heron-class device.

  python run_plan_ibm.py            # transpile to a device model, predict signal, print shot budget

There is deliberately no way to submit these circuits from here. The full plan (320 circuits x 20,000 shots,
about 6.4 million shots) would use far more than the free Open Plan allows; a hardware run of this experiment
needs its own pre-registered plan and must go through run_hardware.py's safeguards.

Uses ten_qubit_loop_experiment.py (same folder).
"""
import sys, numpy as np
import ten_qubit_loop_experiment as T
from qiskit import transpile
from qiskit_aer import AerSimulator

TIMES = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]  # multiples of DT=0.25, so k*t is a whole number of Trotter steps; two-qubit gates (CZ on Heron) up to ~200: 206 at k=2, t=4
WINDINGS = [1, 2]
REALISATIONS = 20                                  # disorder samples: the curve's shape only appears on average
SHOTS = 20_000                                     # binomial error ~7e-4 on a rate of 1e-2 (about 7% of the rate)

def circuits(seed0=100):
    out = []
    for r in range(REALISATIONS):
        T.set_disorder(seed0 + r)
        for k in WINDINGS:
            for t in TIMES:
                qc = T.build_circuit(k, t, measure=True)
                qc.metadata = {"realisation": seed0 + r, "k": k, "t": t,
                               "ideal": T.floquet_success_numpy(k, t)}
                out.append(qc)
    return out

if __name__ == "__main__":
    from qiskit_ibm_runtime.fake_provider import FakeTorino
    qcs = circuits()
    if "--submit" in sys.argv:
        sys.exit("Not available: this would send ~6.4 million shots with no cost safeguards. The 10-qubit hardware\n"
                 "run needs its own pre-registered plan and run_hardware.py's checks; nothing was sent.")
    else:
        backend = FakeTorino(); sim = AerSimulator.from_backend(backend)
        print(f"{len(qcs)} circuits x {SHOTS} shots = {len(qcs)*SHOTS:.1e} shots")
        T.set_disorder(100)
        for k, t in [(2, 0.5), (2, 1.0), (2, 2.0), (2, 4.0), (1, 2.0)]:
            qc = T.build_circuit(k, t, measure=True)
            tq = transpile(qc, backend, optimization_level=3, seed_transpiler=3)
            c = sim.run(tq, shots=SHOTS, seed_simulator=int(1e5 * k + 1e3 * t)).result().get_counts()
            print(f"k={k} t={t}: {tq.count_ops().get('cz', 0)} CZ gates, ideal {T.floquet_success_numpy(k, t):.3e}, "
                  f"device model {c.get('0' * 10, 0) / SHOTS:.3e}")
