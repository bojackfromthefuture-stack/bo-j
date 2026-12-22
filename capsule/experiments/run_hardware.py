"""
Run the two small capsule experiments on a real IBM quantum chip, under HARDWARE_PLAN_v3.txt,
spread over several 28-day windows and without ever spending money.

  python run_hardware.py check                     # free: account, plan, free time, chip, ledger. No jobs.
  python run_hardware.py cost                      # ~4,000 shots (a few seconds): chip time per shot
  python run_hardware.py null                      # window 1: the A/B null test
  python run_hardware.py shortgap --part 1         # window 2: short-gap test, gaps 0 and 300 us
  python run_hardware.py shortgap --part 2         # window 3: short-gap test, gaps 20 and 100 us
  python run_hardware.py retrieve JOB_ID           # fetch a test job's result after an interruption (free)
  python run_hardware.py analyse FILE.json         # re-analyse saved raw data, offline

Safeguards (each one stops the script before anything is sent):
  1. Open Plan only. The account must name one instance explicitly; its plan name must contain "Open" and
     IBM must report its pricing type as "free". Anything else (paygo, paid, trial, subscription, unknown)
     is refused.
  2. One test per 28-day window. Before a test is sent, the ledger of this project's real jobs
     (logs/hardware/ledger.jsonl) must show no test in the last 28 days, and IBM must report that no more
     than a cost check's worth of time (30 s) has been used in the current window.
  3. A hard ceiling of 300 s of chip time per test job, half of the free 10 minutes, whatever IBM reports
     as left. Projections use a cost measured on the same real chip, multiplied by 1.5; the job is sent
     only if the projection fits under the ceiling and inside the free time left minus a 60 s margin.
  4. Every job carries max_execution_time (IBM stops it at the cap). A cost check is capped at 15 s.
  5. Every circuit of a test job runs on the same physical qubits, and arms A and B must compile to the
     same gate counts, or nothing is sent. (Each job is placed against that day's calibration, so the two
     short-gap parts, weeks apart, will usually use different qubits.)
  6. Nothing is sent until you type YES after seeing the chip, the shots and the projected time.

Your API key is never saved. Every real run asks for it at a hidden prompt and passes it straight to IBM's library,
which keeps it in memory until the run ends; a saved account (the .qiskit folder) is never used. The run stops before
asking if a setting in the environment could send the key elsewhere, log it, or skip the plan check.

Add --fake to rehearse any mode locally on IBM's simulated Heron chip (no account, no cost). Rehearsal
files go to logs/hardware/rehearsal/, which git ignores; a real run never reads them.
"""
import argparse, hashlib, json, math, os, re, sys, time
from datetime import datetime, timedelta, timezone
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lab_null_test as NULL                      # noqa: E402
import short_gap_capsule as GAP                   # noqa: E402

PLAN_NAME = "HARDWARE_PLAN_v3.txt"
PLAN_FILE = os.path.join(HERE, "..", PLAN_NAME)
REAL_DIR = os.path.join(HERE, "..", "logs", "hardware")
FAKE_DIR = os.path.join(REAL_DIR, "rehearsal")
FREE_SECONDS = 600            # Open Plan: 10 minutes per 28-day rolling window
WINDOW = timedelta(days=28)
MARGIN = 60                   # never plan to use the last minute
TEST_CEILING = 300            # hard cap on any test job, seconds of chip time (plan section 1)
COST_CAP = 15                 # cap on the cost-check job
COST_ALLOWANCE = 30           # IBM-reported use in the window that still counts as "only a cost check"
PUB_SHOTS = 10_000            # shots per pub; arms alternate pub by pub
NULL_SHOTS = 200_000          # per arm (plan section 4)
GAP_SHOTS = 100_000           # per arm per gap (plan section 5)
GAP_PARTS = {1: [0, 300], 2: [20, 100]}
MIN_SHOTS = 50_000            # smallest reduced run the plan allows, per arm (per gap)
COST_SHOTS = 2_000            # per arm in the cost check
SAFETY = 1.5                  # projections are multiplied by this
# The exact library versions this script was checked against (requirements-ibm.txt). A real run refuses any
# other version: IBM's API changes between releases, and an unchecked change could break a safeguard.
PINNED = {"qiskit-ibm-runtime": "0.52.1", "qiskit": "2.6.2", "qiskit-aer": "0.18.4",
          "qiskit-mitigation": "0.1.1", "samplomatic": "0.21.0", "ibm-quantum-schemas": "0.13.20261016"}
SEED = 7


# ----------------------------------------------------------------------------------------- account ---
def plan_hash():
    with open(PLAN_FILE, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def check_versions():
    """Refuse a real run unless the installed Qiskit packages are exactly the pinned ones."""
    from importlib import metadata
    wrong = []
    for pkg, want in PINNED.items():
        try:
            have = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            have = "not installed"
        if have != want:
            wrong.append(f"{pkg} {have} (needs {want})")
    if wrong:
        sys.exit("STOP: these packages are not the versions this script was checked against:\n  " + "\n  ".join(wrong) +
                 "\nInstall them with:  pip install --require-hashes --only-binary :all: -r requirements-ibm.txt\n"
                 "Nothing was sent.")


# Settings in the environment that the IBM library reads and that would weaken the key's protection.
RISKY_ENV = {
    "IAM_URL": "makes the IBM library send your API key to that address instead of IBM's sign-in service",
    "QISKIT_IBM_RUNTIME_LOG_FILE": "makes the IBM library write its log, which can include sign-in details, to a file",
    "QISKIT_FUNCTIONS_EXPERIMENTAL": "makes the IBM library skip the plan and pricing lookup this runner relies on",
    "QISKIT_IBM_TOKEN": "keeps an API key in an environment variable, where other programs can read it",
    "REQUESTS_CA_BUNDLE": "replaces the certificates that prove a site is IBM's: whoever controls it can read the key",
    "CURL_CA_BUNDLE": "replaces the certificates that prove a site is IBM's: whoever controls it can read the key",
    "SSLKEYLOGFILE": "writes the encryption secrets of every connection, the key's included, to a file",
}
PROXY_ENV = ("HTTPS_PROXY", "ALL_PROXY")      # harmless with TLS intact (the risky ones above), but worth saying
CRN_PREFIX = "crn:v1:bluemix:public:quantum-computing:"     # IBM Quantum instances on IBM's public cloud
# Open Plan instances exist only in us-east (IBM's plans overview). The account and instance parts are letters, digits
# and dashes; a stricter check also keeps the region, which becomes part of the host name, from being anything else.
CRN_PATTERN = re.compile(re.escape(CRN_PREFIX) + r"us-east:a/[A-Za-z0-9]+:[A-Za-z0-9-]+::")
KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]+")   # IBM API keys use these characters only (URL-safe)
_SECRETS = []                 # this run's API key, held only so that it can be blanked out of anything written
# What this run has sent and how far it got, so that Ctrl-C can say exactly what to do next.
_RUN = {"sending": None, "attempt": None, "sent": [], "result": None, "file": None}


def scrub(text):
    """Replace the API key, should any message ever contain it, before it is printed or written to a file."""
    for k in _SECRETS:
        text = text.replace(k, "<key>")
    return text


# IBM's cloud SDK (ibm-cloud-sdk-core), which the library uses to list instances and to look up each instance's plan
# and pricing, also takes service addresses, and even "disable TLS checks", from these sources. Any of them could
# send the sign-in token elsewhere or return a fake "free" pricing, so none may be present.
SDK_SERVICES = ("GLOBAL_SEARCH", "GLOBAL_CATALOG", "RESOURCE_CONTROLLER")
SDK_ENV = ("IBM_CREDENTIALS_FILE", "VCAP_SERVICES")
SDK_FILE = "ibm-credentials.env"


def check_environment():
    """Refuse to ask for the key while a setting is present that could leak it or bypass a check."""
    present = {k.upper() for k, v in os.environ.items() if v}                 # names in any case (Windows: upper)
    found = [f"  {k}: {why}" for k, why in RISKY_ENV.items() if k in present]
    why_sdk = "gives IBM's cloud SDK another address or settings for the instance and plan lookups"
    found += [f"  {k}: {why_sdk}" for k in sorted(os.environ)
              if k in SDK_ENV or any(k.upper().startswith(p) for p in SDK_SERVICES)]
    found += [f"  file {f}: {why_sdk}" for f in {os.path.join(os.getcwd(), SDK_FILE),
                                                 os.path.join(os.path.expanduser("~"), SDK_FILE)}
              if os.path.isfile(f)]
    if os.environ.get("QISKIT_IBM_RUNTIME_LOG_LEVEL", "").strip().upper() == "DEBUG":
        found.append("  QISKIT_IBM_RUNTIME_LOG_LEVEL=DEBUG: makes the IBM library log its requests in full")
    if found:
        sys.exit("STOP: these settings are present in this window's environment:\n" + "\n".join(found) +
                 "\nRemove them (or open a new window without them) and run again. Nothing was asked for or sent.")
    proxies = [k for k in PROXY_ENV if k in present]
    if not proxies:
        import urllib.request                    # Windows registry or macOS network settings, as requests uses them
        try:
            if {"https", "all"} & set(urllib.request.getproxies()):
                proxies = ["the system's proxy settings"]
        except Exception:
            pass
    if proxies:                                  # names only: a proxy address can hold a password
        print(f"NOTE: a proxy is set ({', '.join(proxies)}). The connection to IBM stays encrypted through it, and IBM's\n"
              "certificates are checked against the list installed with the pinned packages (certifi), so the proxy\n"
              "cannot read the key.\n")


SAVED_ACCOUNTS = os.path.join(os.path.expanduser("~"), ".qiskit", "qiskit-ibm.json")   # IBM's library's file


def warn_saved_account():
    """The runner never uses a saved account; if one exists, say that it holds a key in plain text. Only the file's
    size is looked at, never its contents (asking IBM's library would create an empty file; an empty one is '{}')."""
    try:
        saved = os.path.getsize(SAVED_ACCOUNTS) > 2
    except OSError:
        saved = False
    if saved:
        print(f"WARNING: an IBM account is saved on this computer ({SAVED_ACCOUNTS}). It holds an API key in plain\n"
              "text. This runner never uses it. Delete that file, then delete that key on IBM's API keys page.\n")


def read_instance(instance=None):
    """The Open Plan instance's CRN, from --instance or typed in. A CRN is an address, not a password."""
    if not instance:
        try:
            instance = input("Open Plan instance CRN (the crn:v1:... string on IBM's Instances page): ")
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nNo CRN given. Nothing was sent.")
    crn = instance.strip()
    if not CRN_PATTERN.fullmatch(crn):
        pasted_key = "" if crn.startswith("crn:") else (
            "\nIf you pasted your API key here by mistake, it was shown on screen: delete that key on IBM's API keys\n"
            "page and create a new one.")
        sys.exit(f"STOP: that is not an Open Plan instance CRN (it must look like {CRN_PREFIX}us-east:a/...::).\n"
                 f"Copy it from the Instances page on quantum.cloud.ibm.com. Nothing was sent.{pasted_key}")
    return crn


def read_key():
    """Ask for the API key at a hidden prompt. It stays in this run's memory only: never saved, printed or logged."""
    import getpass, warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)     # a window that cannot hide input: refuse
        try:
            key = getpass.getpass("Paste your IBM API key, then press Enter (nothing appears as you paste): ")
        except getpass.GetPassWarning:
            sys.exit("STOP: this window cannot hide what you type, so the key was not asked for. Run the command in\n"
                     "Command Prompt, PowerShell or Terminal. Nothing was sent.")
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nNo key given. Nothing was sent.")
    key = key.strip()
    if not KEY_PATTERN.fullmatch(key):
        sys.exit("STOP: that is not an IBM API key (it is empty, or has characters other than letters, digits, - and _).\n"
                 "Nothing was sent.")
    return key


def ibm_reason(e):
    """IBM's library wraps the real failure (a status code from IBM, or a network error) in a generic message. Return
    the wrapped causes, blanked of the key, and what each kind of failure means, so the person knows what to do."""
    chain, seen, x = [], set(), e
    while x is not None and id(x) not in seen and len(chain) < 4:
        seen.add(id(x))
        chain.append(x)
        x = x.__cause__ or x.__context__
    status = next((getattr(c, "status_code", None) for c in chain if getattr(c, "status_code", None)), None)
    if status is None:
        status = next((getattr(getattr(c, "response", None), "status_code", None) for c in chain
                       if getattr(getattr(c, "response", None), "status_code", None)), None)
    names = {type(c).__name__ for c in chain}
    if status in (400, 401, 403):
        meaning = ("IBM rejected the key, or the key has no access to this instance: check it on IBM's API keys page,\n"
                   "or create a new one.")
    elif status == 429 or (status and status >= 500):
        meaning = "IBM's service had a temporary problem: wait a minute or two and try again with the same key."
    elif names & {"ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout", "SSLError", "ProxyError",
                  "MaxRetryError", "NameResolutionError", "NewConnectionError"}:
        meaning = ("this computer could not reach IBM (internet connection, firewall, proxy or antivirus): check the\n"
                   "connection and try again.")
    else:
        meaning = "the cause is not one of the usual ones: send the lines above as they are."
    lines = [f"  {type(c).__name__}: {scrub(str(c))[:200]}" for c in chain]
    return "\n".join(lines) + (f"\n  (HTTP status {status})" if status else "") + "\nWhat it means: " + meaning


def connect(instance=None):
    """Return (service, info). Refuse anything that is not an explicit Open Plan instance.

    The API key is asked for at a hidden prompt on every run and passed straight to IBM's library; it is never
    written to disk. A saved account, if any, is never read."""
    check_versions()
    check_environment()
    from qiskit_ibm_runtime import QiskitRuntimeService
    warn_saved_account()
    crn = read_instance(instance)
    key = read_key()
    _SECRETS.append(key)
    try:
        service = QiskitRuntimeService(channel="ibm_quantum_platform", token=key, instance=crn)
    except Exception as e:
        sys.exit("STOP: IBM could not be reached, or did not accept this key and instance. IBM's library reports:\n" +
                 ibm_reason(e) + "\nNothing was sent.")
    del key
    entry = next((i for i in service.instances() if i.get("crn") == crn), None)
    if entry is None:
        sys.exit("STOP: this instance was not found among this account's instances. Use the instance's CRN (the long\n"
                 "'crn:v1:...' string on IBM's Instances page), not its name. Nothing was sent.")
    plan, pricing = str(entry.get("plan", "")), str(entry.get("pricing_type", ""))
    print(f"instance: {entry.get('name')}  plan: {plan!r}  pricing: {pricing!r}")
    if "open" not in plan.lower() or pricing.strip().lower() != "free":
        sys.exit("STOP: this instance is not confirmed as the free Open Plan (plan name must contain 'Open' and\n"
                 "pricing must be 'free'). Nothing was sent. Do not work around this check.")
    return service, {"instance_name": entry.get("name"), "plan": plan, "pricing_type": pricing}


def usage(service, when=""):
    """(remaining, consumed) seconds in the current 28-day window, as IBM reports them.

    IBM now counts usage in resource units (1 RU = 1 minute of QPU time for standard workloads) and says
    the older seconds fields may go stale or disappear. Both are read; where both are present, the more
    cautious value is used (the larger consumption, the smaller remainder). With neither, 0 s are left."""
    u = service.usage()

    def num(key, scale=1.0):
        v = u.get(key)
        return None if v is None else float(v) * scale

    used = [x for x in (num("usage_consumed_ru", 60), num("usage_consumed_seconds")) if x is not None]
    left = [x for x in (num("usage_remaining_ru", 60), num("usage_remaining_seconds")) if x is not None]
    consumed = max(used) if used else float("nan")
    if left:
        rem = min(left)
    elif used:
        rem = FREE_SECONDS - consumed
    else:
        rem = 0.0
    print(f"IBM reports{when}: {consumed:.0f} s used in this 28-day window, {rem:.0f} s of free chip time left")
    return rem, consumed


def pick_backend(service, name=None):
    cands = list(service.backends(min_num_qubits=7, dynamic_circuits=True, operational=True, simulator=False))
    if name is not None:
        cands = [b for b in cands if b.name == name]
        if not cands:
            sys.exit(f"STOP: {name}, the chip the cost check measured, is not available now. Run the cost check\n"
                     f"again (plan section 3) so the cost is measured on the chip the test will use.")
    if not cands:
        sys.exit("STOP: no operational chip with dynamic circuits is available to this instance.")
    best = min(cands, key=lambda b: b.status().pending_jobs)
    print(f"chip: {best.name}  ({best.num_qubits} qubits, {best.status().pending_jobs} jobs queued)")
    return best


class FakeService:
    """--fake: a pretend Open Plan instance with the given free time, for rehearsals."""
    def __init__(self, remaining=FREE_SECONDS, consumed=0.0):
        self.remaining, self.consumed = remaining, consumed

    def usage(self):
        return {"usage_remaining_seconds": self.remaining, "usage_consumed_seconds": self.consumed}


def out_dir(args):
    return FAKE_DIR if args.fake else REAL_DIR


def setup(args, chip=None):
    if args.fake:
        from qiskit_ibm_runtime.fake_provider import FakeTorino
        print("REHEARSAL on IBM's simulated chip (FakeTorino): nothing is sent to IBM, nothing is used.")
        return FakeService(args.fake_remaining, args.fake_consumed), FakeTorino(), {"plan": "fake", "pricing_type": "fake"}
    service, info = connect(args.instance)
    return service, pick_backend(service, chip), info


# ------------------------------------------------------------------------------------------ ledger ---
def ledger_path(args):
    return os.path.join(out_dir(args), "ledger.jsonl")


def ledger(args):
    p = ledger_path(args)
    if not os.path.exists(p):
        return []
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def ledger_add(args, **entry):
    os.makedirs(out_dir(args), exist_ok=True)
    entry["utc"] = datetime.now(timezone.utc).isoformat()
    with open(ledger_path(args), "a") as f:
        f.write(scrub(json.dumps(entry)) + "\n")


def attempts(args, kind, part=None):
    """{attempt id: its latest ledger entry} for every send of this test (kind and part)."""
    out = {}
    for e in ledger(args):
        if e.get("kind") == kind and e.get("part") == part and e.get("attempt"):
            out[e["attempt"]] = e
    return out


def first_send(args, att):
    """utc of the attempt's original send (its first 'sending' entry); later entries never change it."""
    return next((e["utc"] for e in ledger(args) if e.get("attempt") == att and e.get("status") == "sending"), None)


def stop(args, msg):
    """Stop a real run; in a rehearsal, say where a real run would stop and carry on."""
    if args.fake:
        print("(rehearsal) a real run would stop here: " + msg.replace("\n", " "))
    else:
        sys.exit(msg)


def window_check(args, consumed, kind, part=None):
    """Plan section 2: at most one test per 28-day window, in the order null, short-gap 1, short-gap 2."""
    now = datetime.now(timezone.utc)
    recent = [e for e in ledger(args) if e.get("kind") in ("null", "shortgap") and e.get("status") == "sending"
              and now - datetime.fromisoformat(e["utc"]) < WINDOW]     # the window runs from each send (addendum A)
    if recent:
        last = max(datetime.fromisoformat(e["utc"]) for e in recent)
        ibm_day = datetime.combine(last.date() + timedelta(days=29), datetime.min.time(), timezone.utc)
        stop(args, f"STOP: a test was already sent on {last:%Y-%m-%d %H:%M:%S} UTC. Plan section 2 allows one test per\n"
                   f"28-day window; the next is allowed from {last + WINDOW:%Y-%m-%d %H:%M:%S} UTC, and only once IBM's\n"
                   f"28-day usage figure shows no more than {COST_ALLOWANCE:.0f} s. IBM counts whole UTC days, so in practice\n"
                   f"from {ibm_day:%Y-%m-%d %H:%M} UTC. Run  python run_hardware.py check  first.")
    if not np.isfinite(consumed) or consumed > COST_ALLOWANCE:
        stop(args, f"STOP: IBM reports {consumed:.0f} s already used in this window, more than a cost check (or no\n"
                   f"figure at all). Plan section 2 runs a test only in a window with no other use.")
    done = [e for e in ledger(args) if e.get("status") == "done"]
    for att, last in attempts(args, kind, part).items():
        if last["status"] in ("done", "nodata"):
            continue
        if last["status"] == "unreadable":
            stop(args, f"STOP: IBM returned results for an earlier {kind} job ({last['job_id']}) that this runner could\n"
                       f"not read. The test is not sent again. Once the reading is fixed, run:\n"
                       f"  python run_hardware.py retrieve {last['job_id']}   (addendum B, point 2)")
        if last.get("job_id"):
            stop(args, f"STOP: an earlier {kind} job ({last['job_id']}) was sent and its outcome is not known. It may\n"
                       f"still complete on IBM, so this test is not sent again until it is resolved. Run:\n"
                       f"  python run_hardware.py retrieve {last['job_id']}   (addendum B, point 2)")
        sent_at = (first_send(args, att) or last["utc"])[:16]
        stop(args, f"STOP: an earlier {kind} send (attempt {att}, {sent_at} UTC) never received a job ID, so\n"
                   f"it is not known whether a job reached IBM. Check the Workloads page on IBM Quantum Platform for a\n"
                   f"job sent then. If there is one:   python run_hardware.py link {att} JOB_ID   then retrieve it.\n"
                   f"If there is none:              python run_hardware.py nodata {att}   (addendum B, point 2)")
    if kind == "null" and any(e.get("kind") == "null" for e in done):
        stop(args, "STOP: the null test has already been completed; it is never repeated (addendum B).")
    if kind == "shortgap" and any(e.get("kind") == "shortgap" and e.get("part") == part for e in done):
        stop(args, f"STOP: short-gap part {part} has already been completed; it is never repeated (addendum B).")
    if kind == "shortgap" and not any(e.get("kind") == "null" for e in done):
        stop(args, "STOP: the null test runs first (plan section 2).")
    if kind == "shortgap" and part == 2 and not any(e.get("kind") == "shortgap" and e.get("part") == 1 for e in done):
        stop(args, "STOP: short-gap part 1 runs before part 2 (plan section 2).")


# ---------------------------------------------------------------------------------------- circuits ---
def same_order(a, b):
    """True if two compiled circuits have the same operations, on the same qubits, in the same order."""
    def seq(c):
        return [(i.operation.name, tuple(c.find_bit(q).index for q in i.qubits)) for i in c.data]
    return seq(a) == seq(b)


def compile_same_layout(backend, circuits):
    """Transpile every circuit onto the same physical qubits; stop if that fails, or if an (A, B) pair has
    different gate counts (plan section 2). The counts are per gate type, outside conditional blocks: the arms
    are meant to differ only in which register sets the flag."""
    from qiskit import transpile
    first = transpile(circuits[0], backend, optimization_level=1, seed_transpiler=SEED)
    layout = first.layout.initial_index_layout(filter_ancillas=True)
    out = [first] + [transpile(c, backend, optimization_level=1, seed_transpiler=SEED, initial_layout=layout)
                     for c in circuits[1:]]
    finals = {tuple(c.layout.final_index_layout()) for c in out}
    if len(finals) != 1:
        sys.exit(f"STOP: the circuits did not all compile onto the same qubits ({finals}). Nothing was sent.")
    for a, b in zip(out[0::2], out[1::2]):                 # circuits come in (arm A, arm B) pairs
        if a.count_ops() != b.count_ops():
            sys.exit(f"STOP: arms A and B compiled to different gate counts ({dict(a.count_ops())} vs "
                     f"{dict(b.count_ops())}). Nothing was sent.")
        if not same_order(a, b):
            sys.exit("STOP: arms A and B compiled to the same gates in a different order (addendum B, point 1).\n"
                     "Nothing was sent.")
    return out, list(finals.pop())


def two_qubit_count(qc):
    return sum(v for k, v in qc.count_ops().items() if k in ("cz", "ecr", "cx", "rzz"))


def sampler_for(backend, cap_seconds):
    from qiskit_ibm_runtime import SamplerV2
    s = SamplerV2(mode=backend)
    s.options.max_execution_time = max(1, int(np.floor(cap_seconds)))
    s.options.dynamical_decoupling.enable = False          # identical, plain timing in both arms
    s.options.twirling.enable_gates = False
    s.options.twirling.enable_measure = False
    return s


def counts_from(pub_result, circuit):
    """Aer-style counts ('reg_n ... reg_1' keys) from a SamplerV2 result, so the analysis code is unchanged."""
    regs = [c.name for c in circuit.cregs][::-1]
    cols = [pub_result.data[r].get_bitstrings() for r in regs]
    out = {}
    for key in map(" ".join, zip(*cols)):
        out[key] = out.get(key, 0) + 1
    return out


def job_seconds(job, wait=True):
    """Chip time IBM reports for a finished job, in seconds; polls because the figures can appear late.

    IBM now reports usage in resource units (1 RU = 60 s of QPU time for standard workloads) and says the
    older seconds fields may go away. The runner polls for both figures, for up to about two minutes, and
    returns the larger of those that appeared, because a larger cost per shot only ever means fewer shots.
    With neither, NaN: the caller then stops."""
    ru = seconds = None
    for _ in range(13 if wait else 1):
        try:
            v = job.usage(resource_units=True)          # 0 until IBM's figure is final
            if v and float(v) > 0:
                ru = float(v) * 60
        except Exception:
            pass
        try:
            u = job.metrics().get("usage", {}) or {}
            for k in ("quantum_seconds", "qpu_charge_time_seconds", "seconds"):
                if u.get(k):
                    seconds = float(u[k])
                    break
        except Exception:
            pass
        if ru is not None and seconds is not None:
            break
        if wait:
            time.sleep(10)
    found = [x for x in (ru, seconds) if x is not None]
    return max(found) if found else float("nan")


def confirm(text, args):
    print("\n" + text)
    if args.fake:
        print("(rehearsal: no confirmation needed)")
        return
    try:
        answer = input("Type YES to send this job to IBM: ")
    except EOFError:                              # Ctrl-D, or Ctrl-Z then Enter on Windows
        answer = ""
    if answer.strip() != "YES":
        sys.exit("Not sent.")


def save_raw(name, job_id, result, args):
    """Save the job's results exactly as the IBM library returned them (pickle; reload with the pinned
    versions: pickle.load(open(path, "rb"))). Returns the path, or None if they could not be saved."""
    import pickle
    d = out_dir(args)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"raw_{name}_{job_id}.pkl")
    try:
        with open(path, "wb") as f:
            pickle.dump(result, f)
    except Exception as e:
        print(f"could not save the raw results ({scrub(str(e))})")
        return None
    print(f"raw results saved: {path}")
    return path


def save(name, record, args):
    d = out_dir(args)
    os.makedirs(d, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(d, f"{name}_{record['backend']}_{stamp}.json")
    with open(path, "w") as f:
        f.write(scrub(json.dumps(record, indent=1)))
    print(f"raw data saved: {path}")
    return path


# ----------------------------------------------------------------------------------------- budget ---
def load_cost(args):
    p = os.path.join(out_dir(args), "cost.json")
    if not os.path.exists(p):
        sys.exit("STOP: run the cost check first:  python run_hardware.py cost" + (" --fake" if args.fake else ""))
    try:
        with open(p) as f:
            cost = json.load(f)
    except (OSError, ValueError):
        cost = None
    try:
        ok = (isinstance(cost, dict) and isinstance(cost.get("backend"), str) and isinstance(cost.get("job_id"), str)
              and isinstance(cost.get("per_shot_seconds"), (int, float)) and not isinstance(cost["per_shot_seconds"], bool)
              and math.isfinite(float(cost["per_shot_seconds"])) and cost["per_shot_seconds"] > 0)
    except (TypeError, ValueError, OverflowError):
        ok = False
    if not ok:
        sys.exit("STOP: cost.json cannot be read (it may have been cut short or edited). Nothing was sent. Run the cost\n"
                 "check again:  python run_hardware.py cost" + (" --fake" if args.fake else ""))
    if not args.fake and (cost.get("fake") or not cost.get("measured")):
        sys.exit("STOP: the saved cost is not a measurement from a real chip. Run:  python run_hardware.py cost")
    if not args.fake and not any(e.get("kind") == "cost" and e.get("status") == "done" and e.get("job_id") == cost["job_id"]
                                 for e in ledger(args)):
        sys.exit(f"STOP: cost.json is from cost check {cost['job_id']}, which the ledger does not show as finished\n"
                 f"(the cost check was interrupted). Nothing was sent. Run:  python run_hardware.py cost")
    return cost


def projected(shots_total, per_shot, extra_per_shot=0.0):
    return SAFETY * shots_total * (per_shot + extra_per_shot)


def budget(rem):
    return min(TEST_CEILING, rem - MARGIN)


def fit_null(limit, per_shot):
    for per_arm in range(NULL_SHOTS, MIN_SHOTS - 1, -PUB_SHOTS):
        if projected(2 * per_arm, per_shot) <= limit:
            return per_arm
    return None


def fit_gap(limit, per_shot, gaps):
    for per_arm in range(GAP_SHOTS, MIN_SHOTS - 1, -PUB_SHOTS):
        if sum(projected(2 * per_arm, per_shot, g * 1e-6) for g in gaps) <= limit:
            return per_arm
    return None


# ------------------------------------------------------------------------------------------- modes ---
def unresolved_lines(args):
    """Every send the ledger has not resolved, each with the command that resolves it (shown by check)."""
    out = []
    for kind, part in (("null", None), ("shortgap", 1), ("shortgap", 2)):
        for att, last in attempts(args, kind, part).items():
            if last["status"] in ("done", "nodata"):
                continue
            name = kind if part is None else f"{kind} part {part}"
            jid = last.get("job_id")
            if last["status"] == "unreadable":
                todo = f"once the reading is fixed:  python run_hardware.py retrieve {jid}"
            elif jid and last["status"] != "unlinked":
                todo = f"python run_hardware.py retrieve {jid}"
            else:
                todo = (f"check IBM's Workloads page, then  python run_hardware.py link {att} JOB_ID  if a job is there,"
                        f" or  python run_hardware.py nodata {att}  if none is")
            out.append(f"UNRESOLVED: {name} attempt {att} ({last['status']}" + (f", job {jid}" if jid else "") +
                       f"). Resolve with: {todo}")
    note = unresolved_cost_note(args).strip()
    if note:
        done = [e for e in ledger(args) if e.get("kind") == "cost" and e.get("status") == "done"]
        todo = (f"nothing needs doing: the tests use cost check {done[-1].get('job_id')}, recorded earlier."
                if done and os.path.exists(os.path.join(out_dir(args), "cost.json")) else
                "no cost is recorded yet, so run  python run_hardware.py cost  before the next test.")
        out.append(note.replace("This would be a new, separate cost check.", "").strip() + "\nResolve with: " + todo)
    return out


def mode_check(args):
    service, backend, info = setup(args)
    rem, consumed = usage(service)
    (ca, cb), q = compile_same_layout(backend, [NULL.build("A"), NULL.build("B")])
    print(f"null test: {two_qubit_count(ca)} / {two_qubit_count(cb)} two-qubit gates (A / B), qubits {q}")
    gap_circs, q2 = compile_same_layout(backend, [GAP.build(a, g) for g in (0, 20, 100, 300) for a in "AB"])
    print(f"short-gap test: {[two_qubit_count(c) for c in gap_circs]} two-qubit gates, all on qubits {q2}")
    print("  (placements shown are for today's calibration; each real job is placed again when it is sent)")
    done = [e for e in ledger(args) if e.get("status") == "done"]
    print(f"ledger: {len(done)} finished {'rehearsal' if args.fake else 'real'} jobs: " + ", ".join(f"{e['kind']} {e['utc'][:10]}" for e in done))
    for line in unresolved_lines(args):
        print(line)
    print(f"plan: {PLAN_NAME} sha256 {plan_hash()[:16]}...  Nothing was sent.")


def unresolved_cost_note(args):
    """Cost checks sent since the last one that finished here, which never finished themselves (Ctrl-C, a broken
    connection, a send IBM did not confirm). Each may have used up to COST_CAP seconds of free time. Once a cost
    check finishes, earlier ones no longer matter: IBM's own usage figure, which every test checks, includes them."""
    entries = [e for e in ledger(args) if e.get("kind") == "cost"]
    last_done = max((i for i, e in enumerate(entries) if e.get("status") == "done"), default=-1)
    entries = entries[last_done + 1:]
    finished = {e.get("job_id") for e in entries if e.get("status") in ("done", "unreadable")}
    jobs = [e["job_id"] for e in entries if e.get("status") == "sent" and e["job_id"] not in finished]
    refused = sum(e.get("status") == "refused" for e in entries)
    no_id = (sum(e.get("status") == "sending" for e in entries) -
             sum(e.get("status") in ("sent", "refused") for e in entries))
    what = ([f"job {', '.join(jobs)}"] if jobs else []) + \
           ([f"{no_id} send(s) that never received a job ID"] if no_id > 0 else []) + \
           ([f"{refused} send(s) IBM did not confirm"] if refused else [])
    if not what:
        return ""
    return (f"\nNOTE: earlier cost checks never finished here ({'; '.join(what)}). Each may have used up to {COST_CAP} s\n"
            f"of free time (check IBM's Workloads page). This would be a new, separate cost check.")


def mode_cost(args):
    service, backend, info = setup(args)
    rem, _ = usage(service)
    if rem - MARGIN < COST_CAP:
        sys.exit("STOP: too little free time left for even a cost check; wait for the window to roll on.")
    circs, qubits = compile_same_layout(backend, [NULL.build("A"), NULL.build("B")])
    confirm(f"COST CHECK on {getattr(backend, 'name', backend)}: {2 * COST_SHOTS:,} shots of the null-test circuits.\n"
            f"Expected 1-3 s of chip time; IBM stops it at {COST_CAP} s. Free time left: {rem:.0f} s.\n"
            f"These shots only measure cost; they are not part of any result (plan section 3)." +
            unresolved_cost_note(args), args)
    s = sampler_for(backend, COST_CAP)
    ledger_add(args, kind="cost", status="sending", backend=getattr(backend, "name", "fake"), cap=COST_CAP)
    _RUN["sending"] = "cost"
    try:
        job = s.run([(c, None, COST_SHOTS) for c in circs])
    except Exception as e:
        ledger_add(args, kind="cost", status="refused", error=scrub(str(e))[:300])
        sys.exit(f"IBM did not confirm the cost check ({e}). If the connection broke, it may still have reached IBM\n"
                 f"(at most {COST_CAP} s, free): check the Workloads page before trying again, and report this before\n"
                 f"changing any setting.")
    ledger_add(args, kind="cost", status="sent", job_id=job.job_id())
    _RUN["sending"] = None
    _RUN["sent"].append(("cost", job.job_id()))
    print(f"job {job.job_id()} sent; waiting...")
    res = job.result()
    save_raw("cost", job.job_id(), res, args)
    try:                                   # the tests read their results the same way: find out now, cheaply
        for i, arm in enumerate("AB"):
            if not counts_from(res[i], NULL.build(arm)):
                raise ValueError("no counts")
    except Exception as e:
        ledger_add(args, kind="cost", status="unreadable", job_id=job.job_id(), error=scrub(str(e))[:300])
        sys.exit(f"STOP: the cost check's results came back in a form this runner cannot read ({e}).\n"
                 f"No test will run until this is fixed (no cost was recorded). Report this before going on.")
    used = job_seconds(job, wait=not args.fake)
    measured = bool(np.isfinite(used) and used > 0)
    if not measured:
        if not args.fake:
            ledger_add(args, kind="cost", status="done", job_id=job.job_id(), chip_seconds=None)
            sys.exit(f"STOP: IBM reported no chip time for job {job.job_id()}, so the cost is unknown and no cost file was\n"
                     "written (an earlier cost file, if any, is still used). Nothing more will be sent. Check the job's\n"
                     "usage on IBM Quantum Platform before trying again.")
        used = 2 * COST_SHOTS * 4e-4                   # rehearsal only: an ASSUMED 0.4 ms per shot
    per_shot = used / (2 * COST_SHOTS)                 # includes fixed job overhead: errs on the high side
    rec = dict(backend=getattr(backend, "name", "fake"), job_id=job.job_id(), shots=2 * COST_SHOTS, qubits=qubits,
               chip_seconds=used, per_shot_seconds=per_shot, measured=measured,
               measured_utc=datetime.now(timezone.utc).isoformat(), fake=bool(args.fake))
    os.makedirs(out_dir(args), exist_ok=True)
    path = os.path.join(out_dir(args), "cost.json")
    try:                                          # written whole, then renamed: an interruption never leaves a
        with open(path + ".tmp", "w") as f:       # half-written cost.json (os.replace is atomic). Saved BEFORE the
            json.dump(rec, f, indent=1)           # ledger says "done"; load_cost uses it only once "done" is there
        os.replace(path + ".tmp", path)
    except OSError as e:
        sys.exit(f"STOP: the cost check finished, but its cost file could not be saved ({e}). Nothing more will be\n"
                 "sent. Fix the cause (a full disk, or a program holding the file), then run the cost check again:\n"
                 "  python run_hardware.py cost")
    ledger_add(args, kind="cost", status="done", job_id=job.job_id(), chip_seconds=used if measured else None)
    label = "measured" if measured else "ASSUMED for the rehearsal, not measured"
    print(f"\ncost check: {used:.1f} s of chip time ({label}) -> {per_shot * 1e3:.3f} ms per shot (upper estimate)")
    print(f"projected with x{SAFETY} safety, against the {TEST_CEILING} s ceiling per test:")
    n = fit_null(TEST_CEILING, per_shot)
    print(f"  window 1, null test: " + (f"{n:,} shots per arm, {projected(2 * n, per_shot):.0f} s" if n else "does not fit"))
    for part, gaps in GAP_PARTS.items():
        m = fit_gap(TEST_CEILING, per_shot, gaps)
        print(f"  window {part + 1}, short-gap part {part} (gaps {gaps} us): " +
              (f"{m:,} shots per arm per gap, {sum(projected(2 * m, per_shot, g * 1e-6) for g in gaps):.0f} s"
               if m else "does not fit"))


def interleaved_pubs(circ_a, circ_b, per_arm):
    pubs, arms = [], []
    for _ in range(per_arm // PUB_SHOTS):
        pubs += [(circ_a, None, PUB_SHOTS), (circ_b, None, PUB_SHOTS)]
        arms += ["A", "B"]
    return pubs, arms


def run_test(args, backend, service, kind, label, pubs, est, meta, part=None):
    rem, consumed = usage(service, " (re-checked just before sending)")
    window_check(args, consumed, kind, part)
    if est > budget(rem):
        sys.exit(f"STOP: projected {est:.0f} s is above the limit of {budget(rem):.0f} s (the {TEST_CEILING} s ceiling,\n"
                 f"or the free time left minus {MARGIN} s). Nothing was sent.")
    cap = min(budget(rem), est)
    shots = sum(p[2] for p in pubs)
    confirm(f"{label} on {getattr(backend, 'name', backend)}: {shots:,} shots in {len(pubs)} alternating pubs.\n"
            f"Projected chip time (with x{SAFETY} safety): {est:.0f} s. IBM stops it at {cap:.0f} s.\n"
            f"Free time left: {rem:.0f} s of the free Open Plan allowance; this cannot be charged.", args)
    s = sampler_for(backend, cap)
    meta = dict(meta, cap=cap, projected=est, backend=getattr(backend, "name", "fake"))
    att = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + os.urandom(3).hex()
    ledger_add(args, kind=kind, part=part, attempt=att, status="sending", meta=meta)
    _RUN["sending"], _RUN["attempt"] = kind, att
    try:
        job = s.run(pubs)
    except Exception as e:                # the "sending" entry stays: it blocks a resend until resolved (fail-safe)
        sys.exit(f"IBM did not confirm the send. What IBM's library reported (key blanked):\n{ibm_reason(e)}\n"
                 f"The test may still have reached IBM. Nothing more will be sent." + unconfirmed_steps(att))
    ledger_add(args, kind=kind, part=part, attempt=att, status="sent", job_id=job.job_id(), meta=meta)
    _RUN["sending"] = None
    _RUN["sent"].append((kind, job.job_id()))
    print(f"job {job.job_id()} sent; waiting (queue times vary). If this is interrupted, the job still runs on IBM;\n"
          f"fetch its result later with:  python run_hardware.py retrieve {job.job_id()}")
    return finish(args, job, kind, part, meta, attempt=att)


def finish(args, job, kind, part, meta, info=None, attempt=None):
    """Wait for a sent test job; save whatever pubs came back BEFORE recording the test as done; then analyse.

    Addendum B, point 2: a job with no data is recorded as "nodata" (the test is sent again in a later window);
    a job that returned data, even only some pubs, counts as completed and is analysed as it is; a job whose
    outcome is unknown (an error on this side) is recorded as "failed" and blocks a resend until retrieved."""
    jid = job.job_id()
    try:
        res = job.result()
        _RUN["result"] = jid
    except Exception as e:
        state = ""
        try:
            state = str(job.status())
        except Exception:
            pass
        if state.upper().endswith(("CANCELLED", "ERROR")):
            ledger_add(args, kind=kind, part=part, attempt=attempt, status="nodata", job_id=jid, ibm_status=state,
                       error=scrub(str(e))[:300])
            sys.exit(f"IBM reports the job {state} with no result ({e}). It used this window; under addendum B the\n"
                     f"same test is sent again in the next allowed window. Nothing more will be sent now.")
        ledger_add(args, kind=kind, part=part, attempt=attempt, status="failed", job_id=jid, error=scrub(str(e))[:300])
        sys.exit(f"The job's outcome is not known here ({e}). It may still complete on IBM. Nothing more will be\n"
                 f"sent, and this test will not be sent again until it is resolved. Later, run:\n"
                 f"  python run_hardware.py retrieve {jid}")
    n_returned = len(res) if res is not None else 0
    if n_returned == 0:
        ledger_add(args, kind=kind, part=part, attempt=attempt, status="nodata", job_id=jid,
                   ibm_status="returned no data")
        sys.exit("IBM returned no data for this job. It used this window; under addendum B the same test is sent\n"
                 "again in the next allowed window. Nothing more will be sent now.")
    name = "null" if kind == "null" else f"shortgap_part{part}"
    raw = save_raw(name, jid, res, args)
    used = job_seconds(job, wait=not args.fake)
    circuits = test_circuits(kind, part)
    order = pub_order(kind, part, meta["per_arm"])
    rec = dict(test=kind, part=part, plan=PLAN_NAME, plan_sha256=plan_hash(), backend=meta["backend"],
               job_id=jid, fake=bool(args.fake), chip_seconds=used if np.isfinite(used) else None,
               max_execution_time=meta["cap"], projected_seconds=meta["projected"], shots_per_arm=meta["per_arm"],
               pub_shots=PUB_SHOTS, transpile_seed=SEED, qubits=meta["qubits"],
               two_qubit_gates=meta["two_qubit_gates"], cost_job_id=meta["cost_job_id"],
               finished_utc=datetime.now(timezone.utc).isoformat(), instance=info or meta.get("instance"),
               pubs_planned=len(order), pubs_returned=min(n_returned, len(order)), pubs=[])
    if kind == "shortgap":
        rec["gaps_us"] = GAP_PARTS[part]
    for i, (g, a) in enumerate(order[:n_returned]):
        entry = {"arm": a}
        if g is not None:
            entry["gap_us"] = g
        try:
            entry["counts"] = counts_from(res[i], circuits[(g, a)])
        except Exception as e:                       # keep going: the other pubs are still data
            entry["counts"], entry["error"] = {}, scrub(str(e))[:200]
        rec["pubs"].append(entry)
    readable = sum(1 for p in rec["pubs"] if p["counts"])
    rec["pubs_readable"], rec["raw_file"] = readable, (os.path.basename(raw) if raw else None)
    path = save(name, rec, args)
    if readable == 0:
        ledger_add(args, kind=kind, part=part, attempt=attempt, status="unreadable", job_id=jid,
                   raw_file=rec["raw_file"], error=next((p.get("error") for p in rec["pubs"] if p.get("error")), None))
        sys.exit(f"IBM returned {n_returned} pub results, but this runner could not read any of them "
                 f"({rec['pubs'][0].get('error')}).\n"
                 f"The test is NOT recorded as completed and will not be sent again. The raw results are saved "
                 f"({raw or 'saving failed'}),\nand IBM keeps them: once the reading is fixed, run:  "
                 f"python run_hardware.py retrieve {jid}")
    ledger_add(args, kind=kind, part=part, attempt=attempt, status="done", job_id=jid, file=os.path.basename(path),
               raw_file=rec["raw_file"], chip_seconds=used if np.isfinite(used) else None,
               pubs_returned=rec["pubs_returned"], pubs_readable=readable)
    _RUN["file"] = path
    if readable < rec["pubs_planned"]:
        print(f"PARTIAL DATA: {readable} of {rec['pubs_planned']} pubs came back readable ({rec['pubs_returned']} "
              f"returned); analysed as they are (addendum B, point 2). The test counts as completed.")
    try:
        (analyse_null if kind == "null" else analyse_gap)(rec)
    except Exception as e:
        print(f"The analysis failed ({scrub(str(e))}), but the data are saved: {path}\nRun:  python run_hardware.py analyse {path}")
    return rec


def test_circuits(kind, part):
    """Untranspiled circuits keyed by (gap, arm): only their classical registers are used, to read results."""
    if kind == "null":
        return {(None, a): NULL.build(a) for a in "AB"}
    return {(g, a): GAP.build(a, g) for g in GAP_PARTS[part] for a in "AB"}


def pub_order(kind, part, per_arm):
    """(gap, arm) of every pub, in the order they were sent."""
    blocks = per_arm // PUB_SHOTS
    if kind == "null":
        return [(None, a) for _ in range(blocks) for a in "AB"]
    return [(g, a) for g in GAP_PARTS[part] for _ in range(blocks) for a in "AB"]


def mode_null(args):
    cost = load_cost(args)
    service, backend, info = setup(args, chip=None if args.fake else cost["backend"])
    rem, _ = usage(service)
    per_arm = fit_null(budget(rem), cost["per_shot_seconds"])
    if not per_arm:
        sys.exit("STOP: the null test does not fit (plan section 6). Nothing was sent.")
    (ca, cb), qubits = compile_same_layout(backend, [NULL.build("A"), NULL.build("B")])
    pubs, _ = interleaved_pubs(ca, cb, per_arm)
    meta = dict(per_arm=per_arm, qubits=qubits, cost_job_id=cost["job_id"], instance=info,
                two_qubit_gates={"A": two_qubit_count(ca), "B": two_qubit_count(cb)})
    run_test(args, backend, service, "null", "NULL TEST", pubs, projected(2 * per_arm, cost["per_shot_seconds"]), meta)


def mode_gap(args):
    if args.part not in GAP_PARTS:
        sys.exit("Give --part 1 (gaps 0 and 300 us) or --part 2 (gaps 20 and 100 us).")
    gaps = GAP_PARTS[args.part]
    cost = load_cost(args)
    service, backend, info = setup(args, chip=None if args.fake else cost["backend"])
    rem, _ = usage(service)
    per_arm = fit_gap(budget(rem), cost["per_shot_seconds"], gaps)
    if not per_arm:
        sys.exit("STOP: this part of the short-gap test does not fit (plan section 6). Nothing was sent.")
    circs, qubits = compile_same_layout(backend, [GAP.build(a, g) for g in gaps for a in "AB"])
    pubs, gates = [], {}
    for i, g in enumerate(gaps):
        ca, cb = circs[2 * i], circs[2 * i + 1]
        gates[f"{g}us_A"], gates[f"{g}us_B"] = two_qubit_count(ca), two_qubit_count(cb)
        pubs += interleaved_pubs(ca, cb, per_arm)[0]
    est = sum(projected(2 * per_arm, cost["per_shot_seconds"], g * 1e-6) for g in gaps)
    meta = dict(per_arm=per_arm, qubits=qubits, cost_job_id=cost["job_id"], instance=info, two_qubit_gates=gates)
    run_test(args, backend, service, "shortgap", f"SHORT-GAP TEST, PART {args.part}", pubs, est, meta, part=args.part)


def mode_retrieve(args):
    """Resolve a test job this project sent, e.g. after Ctrl-C or a lost connection. Sends nothing; free."""
    if args.fake or not args.file:
        sys.exit("Give the job ID:  python run_hardware.py retrieve JOB_ID   (real jobs only)")
    job_id = args.file
    entries = [e for e in ledger(args) if e.get("job_id") == job_id]
    sent = next((e for e in entries if e.get("status") == "sent" and e.get("kind") in ("null", "shortgap")), None)
    if sent is None:
        sys.exit("STOP: this job ID is not a test job in this project's ledger (logs/hardware/ledger.jsonl).")
    if any(e.get("unlinked") == job_id for e in ledger(args)):
        sys.exit(f"STOP: job {job_id} was unlinked from its attempt; it is not this test's job. Nothing was changed.")
    if any(e.get("status") in ("done", "nodata") for e in entries):
        sys.exit("This job is already resolved in the ledger; for its data use:  python run_hardware.py analyse FILE.json")
    service, info = connect(args.instance)
    try:
        job = service.job(job_id)
    except Exception as e:
        hint = (f"\nIt was linked by hand; if the link was wrong:  python run_hardware.py unlink {sent.get('attempt')}"
                if sent.get("linked_by_hand") else "")
        sys.exit(f"STOP: IBM could not find job {job_id} ({e}). Nothing was changed.{hint}")
    if sent.get("linked_by_hand"):
        check_linked_job(job, sent)
    state = str(job.status())
    print(f"job {job_id}: IBM reports {state} (no new job is sent, nothing is used)")
    if not state.upper().endswith(("DONE", "CANCELLED", "ERROR")):
        sys.exit("It has not finished yet. Run retrieve again later; nothing was changed.")
    return finish(args, job, sent["kind"], sent.get("part"), sent["meta"], info, attempt=sent.get("attempt"))


def _attempt(args, att):
    for kind, part in (("null", None), ("shortgap", 1), ("shortgap", 2)):
        last = attempts(args, kind, part).get(att)
        if last:
            return kind, part, last
    sys.exit(f"STOP: no send with attempt id {att} in this project's ledger.")


def mode_link(args):
    """Record the job ID of a send that never received one, after finding the job on IBM's Workloads page."""
    if args.fake or not args.file or not args.job:
        sys.exit("Give the attempt id and the job ID:  python run_hardware.py link ATTEMPT JOB_ID")
    kind, part, last = _attempt(args, args.file)
    if last["status"] not in ("sending", "unlinked"):
        sys.exit(f"STOP: attempt {args.file} is not a send without a job ID (its status is {last['status']}).")
    if any(e.get("job_id") == args.job or e.get("unlinked") == args.job for e in ledger(args)):
        sys.exit(f"STOP: job {args.job} is already in the ledger (it belongs to another send or to the cost check).\n"
                 f"Nothing was changed.")
    ledger_add(args, kind=kind, part=part, attempt=args.file, status="sent", job_id=args.job, meta=last["meta"],
               linked_by_hand=True, attempt_utc=first_send(args, args.file))
    print(f"linked. Now run:  python run_hardware.py retrieve {args.job}")


def check_linked_job(job, sent):
    """A job linked by hand must be on the attempt's chip and created within an hour of the attempt."""
    want = sent.get("meta", {}).get("backend")
    try:
        name = job.backend().name
    except Exception:
        name = None
    try:
        created = job.creation_date
        created = created.astimezone(timezone.utc) if created.tzinfo else created.replace(tzinfo=timezone.utc)
    except Exception:
        created = None
    att_utc = datetime.fromisoformat(sent["attempt_utc"]) if sent.get("attempt_utc") else None
    if name != want or created is None or att_utc is None or abs((created - att_utc).total_seconds()) > 3600:
        sys.exit(f"STOP: job {job.job_id()} does not match the attempt it was linked to (chip {name} vs {want}, created "
                 f"{created} vs sent {att_utc}). Nothing was changed. If the link was wrong:\n"
                 f"  python run_hardware.py unlink {sent.get('attempt')}")


def mode_unlink(args):
    """Undo a link made by hand (for example a mistyped job ID); the attempt goes back to 'no job ID'."""
    if args.fake or not args.file:
        sys.exit("Give the attempt id:  python run_hardware.py unlink ATTEMPT")
    kind, part, last = _attempt(args, args.file)
    if not (last["status"] == "sent" and last.get("linked_by_hand")):
        sys.exit(f"STOP: attempt {args.file} has no link made by hand to undo (its status is {last['status']}).")
    ledger_add(args, kind=kind, part=part, attempt=args.file, status="unlinked", meta=last["meta"],
               unlinked=last["job_id"])          # not a send: the window and the send time stay those of the first send
    print(f"unlinked {last['job_id']}. Check IBM's Workloads page again, then link the right job or record nodata.")


def mode_nodata(args):
    """Record that a send without a job ID never reached IBM, after checking IBM's Workloads page."""
    if args.fake or not args.file:
        sys.exit("Give the attempt id:  python run_hardware.py nodata ATTEMPT")
    kind, part, last = _attempt(args, args.file)
    if last["status"] not in ("sending", "unlinked"):
        sys.exit(f"STOP: attempt {args.file} is not a send without a job ID (its status is {last['status']}).")
    print(f"Attempt {args.file}: a {kind} send at {(first_send(args, args.file) or last['utc'])[:16]} UTC that never "
          f"received a job ID.")
    print("Confirm only if IBM Quantum Platform's Workloads page shows NO job sent at that time.")
    if input("Type NO JOB to record that nothing reached IBM: ").strip() != "NO JOB":
        sys.exit("Not confirmed; nothing was changed.")
    ledger_add(args, kind=kind, part=part, attempt=args.file, status="nodata", confirmed_by_hand=True)
    print("Recorded. Under addendum B this test is sent again in the next allowed window.")


# --------------------------------------------------------------------------------------- analysis ---
def fmt_s(x):
    return f"{x:.1f} s" if x is not None and np.isfinite(x) else "not reported (rehearsal)"


def merged(pubs, **sel):
    out = {}
    for p in pubs:
        if all(p[k] == v for k, v in sel.items()):
            for key, c in p["counts"].items():
                out[key] = out.get(key, 0) + c
    return out


def analyse_null(rec):
    (nA, sA, mA), (nB, sB, mB) = (NULL.parse(merged(rec["pubs"], arm=a)) for a in "AB")
    delta, se, ul = NULL.bound(nA, sA, nB, sB)
    print(f"\nNULL TEST on {rec['backend']}{' (rehearsal)' if rec.get('fake') else ''}: {nA:,} + {nB:,} shots, "
          f"chip time {fmt_s(rec['chip_seconds'])}")
    print(f"  P_A(00) = {sA / nA:.5f}   P_B(00) = {sB / nB:.5f}   Delta = {delta:+.5f} ± {se:.5f}  (z = {delta / se:+.2f})")
    print(f"  95% upper limit on eps (presence x coupling model): {ul:.2e}")
    print(f"  Bob's record matches the description: A {mA / nA:.4f}, B {mB / nB:.4f}  (ordinary QM: 0.5 each)")
    if abs(delta / se) >= 5:
        print("  |z| >= 5: a CANDIDATE anomaly only. Plan section 7: replicate before any claim.")
    return delta, se, ul


def analyse_gap(rec):
    print(f"\nSHORT-GAP TEST, part {rec.get('part')}, on {rec['backend']}{' (rehearsal)' if rec.get('fake') else ''}: "
          f"{rec['shots_per_arm']:,} shots per arm per gap, chip time {fmt_s(rec['chip_seconds'])}")
    for g in rec["gaps_us"]:
        r = {a: GAP.analyse(merged(rec["pubs"], gap_us=g, arm=a)) for a in "AB"}
        nA, nB = r["A"]["n"], r["B"]["n"]
        d = r["A"]["p00"] - r["B"]["p00"]
        se = np.sqrt(r["A"]["p00"] * (1 - r["A"]["p00"]) / nA + r["B"]["p00"] * (1 - r["B"]["p00"]) / nB)
        dm = r["A"]["match"] - r["B"]["match"]
        sm = np.sqrt(0.25 / nA + 0.25 / nB)
        g_mem = 2 * (1 - (r["A"]["cal"] + r["B"]["cal"]) / 2)
        print(f"  {g:>3} us: Delta P(00) = {d:+.4f} ± {se:.4f} (z = {d / se:+.2f});  Delta match = {dm:+.4f} ± "
              f"{sm:.4f} (z = {dm / sm:+.2f});  memory channel g = {g_mem:.3f}")
        if abs(d / se) >= 5 or abs(dm / sm) >= 5:
            print("        |z| >= 5: a CANDIDATE anomaly only. Plan section 7: replicate before any claim.")


def mode_analyse(args):
    if not args.file:
        sys.exit("Give the saved JSON file:  python run_hardware.py analyse FILE.json")
    with open(args.file) as f:
        rec = json.load(f)
    (analyse_null if rec["test"] == "null" else analyse_gap)(rec)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["check", "cost", "null", "shortgap", "retrieve", "link", "unlink", "nodata",
                                     "analyse"])
    ap.add_argument("file", nargs="?", help="JOB_ID for retrieve, ATTEMPT for link, unlink and nodata, FILE.json for analyse")
    ap.add_argument("job", nargs="?", help="JOB_ID for link")
    ap.add_argument("--part", type=int, help="short-gap part: 1 (gaps 0, 300 us) or 2 (gaps 20, 100 us)")
    ap.add_argument("--instance", help="Open Plan instance CRN (otherwise it is asked for)")
    ap.add_argument("--fake", action="store_true", help="rehearse on IBM's simulated chip, locally, at no cost")
    ap.add_argument("--fake-remaining", type=float, default=FREE_SECONDS, help=argparse.SUPPRESS)
    ap.add_argument("--fake-consumed", type=float, default=0.0, help=argparse.SUPPRESS)
    a = ap.parse_args()
    try:
        _dispatch(a)
    except SystemExit as e:                       # every stop message passes through scrub before it is shown
        if isinstance(e.code, str):
            raise SystemExit(scrub(e.code)) from None
        raise
    except KeyboardInterrupt:                     # Ctrl-C: no traceback, and say what to do next
        raise SystemExit(interrupted_message()) from None
    except Exception:                             # so does any unexpected error, traceback included
        import traceback
        sys.stderr.write(scrub(traceback.format_exc()))
        raise SystemExit("STOP: unexpected error (above). Nothing more will be sent; report it before going on.") from None


def unconfirmed_steps(att):
    """What to do about a test send that never received a job ID (Ctrl-C, or a send IBM did not confirm)."""
    return (f"\nCheck the Workloads page on IBM Quantum Platform for a job sent just now. Then:\n"
            f"  if there is one:   python run_hardware.py link {att} JOB_ID   and then   retrieve JOB_ID\n"
            f"  if there is none:  python run_hardware.py nodata {att}\n"
            f"Do not send the test again until then (the runner will refuse).")


def interrupted_message():
    """What Ctrl-C leaves behind in this run, and the one thing to do about it."""
    msg = "\nInterrupted. Nothing more will be sent."
    if _RUN["file"]:                       # set only once "done" is in the ledger
        msg += (f"\nTest job {_RUN['result']} has finished, and its result is saved and recorded; nothing is left to do with\n"
                f"IBM. To see the analysis:  python run_hardware.py analyse {_RUN['file']}")
    elif _RUN["result"]:
        msg += (f"\nTest job {_RUN['result']} has finished on IBM, but its result was not recorded here yet. Record it with:\n"
                f"  python run_hardware.py retrieve {_RUN['result']}     (free: it sends nothing). Do not send the test again.")
    elif _RUN["sending"] == "cost":
        msg += (f"\nA cost check was being sent and may have reached IBM (at most {COST_CAP} s of free time). Check IBM's\n"
                "Workloads page; the next cost check will mention it.")
    elif _RUN["sending"]:
        att = _RUN["attempt"]
        msg += (f"\nA test was being sent (attempt {att}) and never received a job ID. It is not known whether it reached\n"
                f"IBM." + unconfirmed_steps(att))
    elif _RUN["sent"]:
        kind, jid = _RUN["sent"][-1]
        if kind == "cost":
            msg += (f"\nCost check job {jid} was sent (at most {COST_CAP} s of free time), but it was not recorded as finished\n"
                    "here, so its cost does not count. Run the cost check again when ready:  python run_hardware.py cost\n"
                    "(it will mention this job).")
        else:
            msg += (f"\nTest job {jid} was sent and still runs on IBM; it is this window's test. Fetch its result with:\n"
                    f"  python run_hardware.py retrieve {jid}     (free: it sends nothing). Do not send the test again.")
    else:
        msg += " Nothing was sent to IBM in this run."
    return msg


def _dispatch(a):
    {"check": mode_check, "cost": mode_cost, "null": mode_null, "shortgap": mode_gap,
     "retrieve": mode_retrieve, "link": mode_link, "unlink": mode_unlink, "nodata": mode_nodata, "analyse": mode_analyse}[a.mode](a)


if __name__ == "__main__":
    main()
