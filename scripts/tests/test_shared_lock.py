"""Test the lock shared by all markets around the Claude part of a digest run.

  A. free lock: taken and released
  B. another market's run (a live process) holds it: this run waits, logs it, and goes
     on once it is released (two real processes; run_digest.py --simulate ok)
  C. lock left over from a process that has ended: taken over, with a warning
  D. held too long: the run fails with a clear message instead of running in parallel

Usage:  py scripts/tests/test_shared_lock.py      (about 15 seconds)
Exit code 0 if every check passes, 1 otherwise.
"""
import json
import logging
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fixture_project import make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
sys.path.insert(0, str(ROOT / "scripts"))
import run_digest as rd  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

checks = []
lines = []


def check(name, good):
    checks.append((name, bool(good)))


class ListHandler(logging.Handler):
    def emit(self, record):
        lines.append(record.getMessage())


lg = logging.getLogger("lock_test")
lg.setLevel(logging.INFO)
lg.addHandler(ListHandler())
tmp = Path(tempfile.mkdtemp(prefix="sharedlock_"))

# ---- A
lock = rd.ClaudeLock("israeli-credit", path=tmp / "a.lock")
lock.acquire(max_wait=5, poll=1, logger=lg)
held = (tmp / "a.lock").exists() and lock.holder()["market"] == "israeli-credit"
lock.release()
check("A free lock taken, then released", held and not (tmp / "a.lock").exists())

# ---- C: a lock from a process that has ended
dead = subprocess.Popen([sys.executable, "-c", "pass"])
dead.wait()
(tmp / "c.lock").write_text(json.dumps({"market": "renewables", "pid": dead.pid, "since": "2026-11-29T08:00:00"}),
                            encoding="utf-8")
lines.clear()
lock = rd.ClaudeLock("israeli-credit", path=tmp / "c.lock")
lock.acquire(max_wait=5, poll=1, logger=lg)
check("C lock from an ended process taken over, with a warning",
      lock.held and any("no longer running; taking it over" in ln for ln in lines))
lock.release()

# ---- D: held too long by a live process
holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
(tmp / "d.lock").write_text(json.dumps({"market": "renewables", "pid": holder.pid, "since": "2026-11-29T09:30:00"}),
                            encoding="utf-8")
lines.clear()
try:
    rd.ClaudeLock("israeli-credit", path=tmp / "d.lock").acquire(max_wait=2, poll=1, logger=lg)
    failed_msg = ""
except rd.RunFailed as exc:
    failed_msg = str(exc)
holder.kill()
print("D:", failed_msg)
check("D held too long: run fails, not in parallel",
      "renewables digest run has been in its Claude part" in failed_msg
      and any("Waiting for the renewables digest run" in ln for ln in lines))

# ---- B: two real processes, the temporary project's own lock file
helper = tmp / "hold.py"
helper.write_text(
    "import sys, time\n"
    f"sys.path.insert(0, r'{ROOT / 'scripts'}')\n"
    "import run_digest as rd\n"
    "lock = rd.ClaudeLock('renewables')\n"
    "lock.acquire(max_wait=60, poll=1)\n"
    "print('held', flush=True)\n"
    "time.sleep(6)\n"
    "lock.release()\n", encoding="utf-8")
h = subprocess.Popen([sys.executable, str(helper)], cwd=ROOT, stdout=subprocess.PIPE, text=True)
h.stdout.readline()  # wait until the helper holds the lock
t0 = time.monotonic()
start = time.time() - 1
r = subprocess.run([sys.executable, "scripts/run_digest.py", "--market", "israeli-credit", "--simulate", "ok",
                    "--retry-wait-seconds", "1"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
took = time.monotonic() - t0
h.wait(timeout=30)
log = max((f for f in (ROOT / "logs").glob("run_digest_israeli-credit_*.log") if f.stat().st_mtime >= start),
          key=lambda f: f.stat().st_mtime)
text = log.read_text(encoding="utf-8")
for ln in text.splitlines():
    if "lock" in ln.lower():
        print("B:", ln[20:])
check("B waits for the other market's run, with a log line",
      "Waiting for the renewables digest run to finish its Claude part" in text)
check(f"B goes on once it is free and completes (exit 0, {took:.0f} s)",
      r.returncode == 0 and "Claude lock free after" in text and "run_digest done" in text and took >= 3)
check("B lock removed afterwards", not rd.CLAUDE_LOCK.exists())

print("=== Shared-lock test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
