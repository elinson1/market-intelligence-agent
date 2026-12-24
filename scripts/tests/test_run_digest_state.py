"""Offline test of run_digest.py's run state: a week already sent is never sent
again, and a week built but not sent is only sent (no collector, no Claude).
Uses a temporary project with made-up data and dry-run email; never calls Claude.

Usage:  py scripts/tests/test_run_digest_state.py
Exit code 0 if every check passes, 1 otherwise.
"""
import json
import sys
import tempfile
from argparse import Namespace
from pathlib import Path

from fixture_project import make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
sys.path.insert(0, str(ROOT / "scripts"))
import run_digest as rd  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

tmp = Path(tempfile.mkdtemp(prefix="runstate_"))
state_file = tmp / "run_state.json"


class TmpState(rd.State):
    def __init__(self, market, enabled=True):
        self.path, self.enabled = state_file, True
        self.data = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}


rd.State = TmpState
calls = []
rd.Run.collect = lambda self: calls.append("collect")
rd.Run.build = lambda self, *a: calls.append("claude")
log_path = rd.setup_logging("israeli-credit")


def run(week):
    calls.clear()
    args = Namespace(market="israeli-credit", dry_run=True, week=week, simulate=None,
                     retry_wait_seconds=None)
    return rd.Run(args, log_path).main()


checks = []
# 1. week already sent: nothing runs
state_file.write_text(json.dumps({"2026-11-15": {"sent_at": "2026-11-22T08:20:00"}}), encoding="utf-8")
code = run("2026-11-15")
checks.append(("already-sent week: exit 0, no collector, no Claude", code == 0 and calls == []))

# 2. built but not sent (sending failed last time): only send
state_file.write_text(json.dumps({"2026-11-22": {
    "digest_date": "2026-11-24",
    "digest_path": "markets/israeli-credit/digests/2026-11-24_digest.html"}}), encoding="utf-8")
code = run("2026-11-22")
st = json.loads(state_file.read_text(encoding="utf-8"))["2026-11-22"]
checks.append(("built-not-sent week: exit 0, no collector, no Claude", code == 0 and calls == []))
checks.append(("dry run recorded, not marked as sent", "dry_run_at" in st and "sent_at" not in st))

# 3. the Claude command pins the permission mode (allow list only), without running Claude
captured = []
real_log_dir, rd.LOG_DIR = rd.LOG_DIR, tmp  # the Claude output file goes to the temp folder
real_run_cmd = rd.run_cmd
rd.find_claude = lambda: "claude"  # not started here, so it need not be installed
rd.run_cmd = lambda cmd, timeout=None, cwd=None, split=False, env=None: (captured.append(cmd) or ((0, "{}", "") if split else (0, "{}")))
args = Namespace(market="israeli-credit", dry_run=True, week=None, simulate=None, retry_wait_seconds=None)
rd.Run(args, log_path).claude_once("2026-11-22", 0)
rd.run_cmd, rd.LOG_DIR = real_run_cmd, real_log_dir
cmd = captured[0] if captured else []
print("Claude command:", " ".join(cmd[1:]))
checks.append(("Claude command has --permission-mode dontAsk",
               "--permission-mode" in cmd and cmd[cmd.index("--permission-mode") + 1] == "dontAsk"))

print("=== Run-state test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
