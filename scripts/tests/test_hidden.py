"""Test hidden runs under pyw.exe (change 5).

  A. run_cmd starts child programs with no window of their own and no input
  B. run_digest.py under pyw.exe, simulated ok and blocked runs: no console
     ("Console: no console window" in the log), log complete, .eml saved, exit codes 0 / 1
  C. a crash under pyw.exe is written to pythonw_errors.log (temporary folder)
  D. (only with --live; one small real Claude request) the trust check, started from
     pyw.exe, passes and opens no window

Uses a temporary project with made-up data (fixture_project.py).
Usage:  py scripts/tests/test_hidden.py [--live]
Exit code 0 if every check passes, 1 otherwise.
"""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fixture_project import REAL_ROOT, make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
sys.path.insert(0, str(ROOT / "scripts"))
import run_digest as rd  # noqa: E402
import winconsole  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

PYW = r"C:\Windows\pyw.exe"
LIVE = "--live" in sys.argv
checks = []


def check(name, good):
    checks.append((name, bool(good)))


# ---- A
seen = {}
real_run = rd.subprocess.run


def fake_run(cmd, **kw):
    seen.update(kw)
    return subprocess.CompletedProcess(cmd, 0, "", "")


rd.subprocess.run = fake_run
rd.run_cmd(["claude.exe", "-p", "x"])
rd.subprocess.run = real_run
check("A child programs start with CREATE_NO_WINDOW", seen.get("creationflags") == 0x08000000)
check("A child programs get no input (stdin closed)", seen.get("stdin") == subprocess.DEVNULL)


# ---- B
def pyw(*args, timeout=300):
    """Runs a script under pyw.exe from the project root; returns (exit code, seconds)."""
    t0 = time.monotonic()
    p = subprocess.run([PYW, *args], cwd=ROOT, timeout=timeout)
    return p.returncode, time.monotonic() - t0


def newest(pattern, after):
    files = [f for f in (ROOT / "logs").glob(pattern) if f.stat().st_mtime >= after]
    return max(files, key=lambda f: f.stat().st_mtime) if files else None


for kind, want_code in (("ok", 0), ("blocked", 1)):
    start = time.time() - 1
    code, secs = pyw("scripts/run_digest.py", "--market", "israeli-credit", "--simulate", kind)
    log = newest("run_digest_israeli-credit_*.log", start)
    text = log.read_text(encoding="utf-8") if log else ""
    eml = newest("email_israeli-credit_*.eml", start)
    print(f"B {kind}: exit {code} in {secs:.0f} s, log {log.name if log else None}, eml {eml.name if eml else None}")
    check(f"B {kind}: exit code {want_code}", code == want_code)
    check(f"B {kind}: no console (log says so)", "Console: no console window" in text)
    check(f"B {kind}: log complete", ("run_digest done" in text) if kind == "ok"
          else ("FAILED: Claude reported DIGEST_FAILED" in text and "Alert 'failed' saved" in text))
    check(f"B {kind}: .eml saved", eml is not None)

# ---- C
tmp = Path(tempfile.mkdtemp(prefix="pywcrash_"))
crash = tmp / "crash.py"
crash.write_text(
    "import sys\n"
    f"sys.path.insert(0, r'{ROOT / 'scripts'}')\n"
    "from pathlib import Path\n"
    "import winconsole\n"
    f"winconsole.errors_to_log_if_no_console(Path(r'{tmp}'))\n"
    "raise RuntimeError('test crash under pyw')\n", encoding="utf-8")
code, _ = pyw(str(crash), timeout=60)
errlog = tmp / "pythonw_errors.log"
text = errlog.read_text(encoding="utf-8") if errlog.exists() else ""
print("C pythonw_errors.log:", " | ".join(text.strip().splitlines()[:2] + text.strip().splitlines()[-1:]))
check("C crash under pyw.exe written to pythonw_errors.log, with time",
      "uncaught error in" in text and "RuntimeError: test crash under pyw" in text)

# ---- D
if LIVE:
    out = tmp / "trust.txt"
    probe = tmp / "trust.py"
    probe.write_text(
        "import sys\n"
        f"sys.path.insert(0, r'{REAL_ROOT / 'scripts'}')\n"
        "from argparse import Namespace\n"
        "from pathlib import Path\n"
        "import run_digest as rd\n"
        f"rd.LOG_DIR = Path(r'{tmp}')\n"
        "rd.setup_logging('israeli-credit')\n"
        "run = rd.Run(Namespace(market='israeli-credit', dry_run=True, week=None, simulate=None,"
        " retry_wait_seconds=None), Path(r'" + str(tmp) + "') / 'x.log')\n"
        "try:\n"
        "    run.trust_check(); res = 'PASSED'\n"
        "except rd.RunFailed as exc:\n"
        "    res = 'FAILED ' + str(exc) + ' ' + ' / '.join(exc.details)\n"
        f"open(r'{out}', 'w', encoding='utf-8').write(res)\n", encoding="utf-8")
    code, secs = pyw(str(probe), timeout=600)
    res = out.read_text(encoding="utf-8") if out.exists() else "no result"
    print(f"D trust check from pyw.exe: {res} ({secs:.0f} s)")
    check("D live: trust check from pyw.exe passes", res == "PASSED")
else:
    print("D live trust check skipped (run with --live; uses one small Claude request)")

print("=== Hidden-run test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
