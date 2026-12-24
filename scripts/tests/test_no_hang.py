"""Test that scheduled runs cannot hang silently.

  A. is_online() returns within its hard limit even if the connection hangs
     (a DNS lookup or connect that never answers)
  B. disable_quick_edit() turns Quick Edit off in a real new console window
     (a click in the window can then no longer pause the run)
  C. the catch-up logs a start line and a result line on every path:
     nothing to send, offline, an internal error

No email is sent; real logs and run state are not changed.
Usage:  py scripts/tests/test_no_hang.py      (about 20 seconds)
Exit code 0 if every check passes, 1 otherwise.
"""
import logging
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import netcheck  # noqa: E402
import run_digest as rd  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

checks = []


def check(name, good):
    checks.append((name, bool(good)))


# ---- A. hard timeout on the internet check
real_connect = netcheck.socket.create_connection
netcheck.socket.create_connection = lambda *a, **k: time.sleep(60)  # never answers
t0 = time.monotonic()
result = netcheck.is_online("smtp.gmail.com", 465, timeout=2)
took = time.monotonic() - t0
netcheck.socket.create_connection = real_connect
check(f"A hanging connection: is_online gives up after {took:.1f} s (limit 7 s) and says offline",
      result is False and took < 8)

# ---- B. Quick Edit off in a real new console window
tmp = Path(tempfile.mkdtemp(prefix="nohang_"))
out = tmp / "console.txt"
probe = tmp / "probe.py"
probe.write_text(
    "import sys\n"
    f"sys.path.insert(0, r'{ROOT / 'scripts'}')\n"
    "import winconsole\n"
    "before = winconsole.quick_edit_is_on()\n"
    "note = winconsole.disable_quick_edit()\n"
    "after = winconsole.quick_edit_is_on()\n"
    f"open(r'{out}', 'w', encoding='utf-8').write(f'{{before}}|{{after}}|{{note}}')\n",
    encoding="utf-8")
subprocess.run([sys.executable, str(probe)], creationflags=subprocess.CREATE_NEW_CONSOLE, timeout=60)
before, after, note = out.read_text(encoding="utf-8").split("|", 2)
print(f"B new console: Quick Edit before={before}, after={after} ({note})")
check("B new console window: Quick Edit off after disable_quick_edit()", after == "False")

# ---- C. catch-up always logs start and result
lines = []


class ListHandler(logging.Handler):
    def emit(self, record):
        lines.append(record.getMessage())


lg = logging.getLogger("nohang_test")
lg.setLevel(logging.INFO)
lg.addHandler(ListHandler())
rd.LOG_DIR = tmp  # no ALERT_NOT_SENT files here
state_file = tmp / "run_state.json"


class TmpState(rd.State):
    def __init__(self, market, enabled=True):
        self.path, self.enabled, self.data = state_file, True, {}


rd.State = TmpState


def run(**kw):
    lines.clear()
    rd.catch_up("israeli-credit", lg, **kw)
    return list(lines)


def has_start_and_result(ls):
    return ls and ls[0].startswith("Catch-up: start") and ls[-1].startswith("Catch-up: result:")


ls = run(dry_run=True)
check("C nothing to send: start and result lines", has_start_and_result(ls))
print("C nothing to send:", " / ".join(ls))

(tmp / "ALERT_NOT_SENT_israeli-credit_20261125_120000.txt").write_text(
    'DATA: {"kind": "failed", "error": "test"}\n', encoding="utf-8")
rd.lock_path = lambda market: tmp / "no.lock"
ls = run(dry_run=True, check=lambda h, p, timeout=10: False)
check("C offline: start, internet check, result 'offline'",
      has_start_and_result(ls) and any("checking internet" in x for x in ls) and "offline" in ls[-1])
print("C offline:", " / ".join(ls))


def broken(*a, **k):
    raise RuntimeError("simulated bug")


real_read = rd.read_unsent_alert
rd.read_unsent_alert = broken
real_send = rd.send_email.send_alert
ls = run(dry_run=True, check=lambda h, p, timeout=10: True)
rd.read_unsent_alert, rd.send_email.send_alert = real_read, real_send
check("C internal error: still start and result lines", has_start_and_result(ls))
print("C internal error:", " / ".join(ls))

print("=== No-hang test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
