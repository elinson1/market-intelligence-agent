"""Test how run_digest.py reads Claude's output and reports failures (change 4).

  A. JSON on the output and warnings on the error output are read separately;
     refused calls are listed as "Tool: target"
  B. simulated untrusted folder: the run fails at once (before the collector) with an
     alert that says what to do, in plain text (no JSON)
  C. simulated blocked run (DIGEST_FAILED with refused calls): the alert shows Claude's
     own explanation and the blocked commands, in plain text
  D. (only with --live; two small real Claude requests) the real trust check passes in
     this folder and fails in a new untrusted folder that has a copy of settings.json

Uses a temporary project with made-up data (fixture_project.py).
No email is sent; real logs and run state are not changed.
Usage:  py scripts/tests/test_claude_output.py [--live]
Exit code 0 if every check passes, 1 otherwise.
"""
import email
import json
import shutil
import sys
import tempfile
from argparse import Namespace
from email import policy
from pathlib import Path

from fixture_project import REAL_ROOT, make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
sys.path.insert(0, str(ROOT / "scripts"))
import run_digest as rd  # noqa: E402
import send_email  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

LIVE = "--live" in sys.argv
tmp = Path(tempfile.mkdtemp(prefix="claudeout_"))
rd.LOG_DIR = tmp
send_email.LOG_DIR = tmp
checks = []


def check(name, good):
    checks.append((name, bool(good)))


# ---- A. reading the output
stdout = json.dumps({"type": "result", "is_error": False, "result": "line one\nDIGEST_FAILED: step 3, x",
                     "permission_denials": [
                         {"tool_name": "WebFetch", "tool_input": {"url": "https://www.jpost.com/a", "prompt": "p"}},
                         {"tool_name": "Bash", "tool_input": {"command": "py -X utf8 scripts/history.py check"}},
                         {"tool_name": "Bash", "tool_input": {"command": "py -X utf8 scripts/history.py check"}}]})
stderr = "Some warning from Claude Code\n"
result = rd.parse_claude_json(stdout)
check("A JSON read from the output alone", result is not None and result["result"].startswith("line one"))
check("A JSON with a warning line appended would not parse (why they are kept apart)",
      rd.parse_claude_json(stdout + "\n" + stderr) is None)
blocked = rd.denial_lines(result)
check("A refused calls listed once each as 'Tool: target'",
      blocked == ["WebFetch: https://www.jpost.com/a", "Bash: py -X utf8 scripts/history.py check"])
details = rd.claude_details(result["result"], result, stderr)
check("A details: what Claude said, blocked list, warnings",
      details[0] == "What Claude said:" and "Blocked by the allow list (2):" in details
      and "Claude Code warnings:" in details)


# ---- B and C. simulated runs, alerts saved as .eml in the temp folder
def sim_run(kind):
    for h in list(rd.log.handlers):
        rd.log.removeHandler(h)
    log_path = rd.setup_logging("israeli-credit")
    run = rd.Run(Namespace(market="israeli-credit", dry_run=True, week=None, simulate=kind,
                           retry_wait_seconds=None), log_path)
    calls = []
    run.collect = lambda: calls.append("collect")
    try:
        code = run.main()
    except rd.RunFailed as exc:
        code = 1 if run.alert("failed", error=str(exc), details=exc.details or None) else 2
    emls = sorted(tmp.glob("*alert-failed.eml"))
    body = ""
    if emls:
        msg = email.message_from_bytes(emls[-1].read_bytes(), policy=policy.default)
        body = msg.get_body(("plain",)).get_content()
        emls[-1].unlink()
    return code, calls, body


code, calls, body = sim_run("untrusted")
print("--- B: alert for an untrusted folder ---\n" + "\n".join(body.splitlines()[:16]) + "\n---")
check("B untrusted: fails before the collector", code == 1 and calls == [])
check("B alert says the folder is not trusted and what to do",
      "does not trust this folder" in body and "What to do:" in body and "Accept the trust dialog" in body
      and "Set-Location" in body)
check("B alert quotes Claude Code's warning", "has not been trusted" in body)
check("B alert is plain text (no JSON)", "{" not in body and '"is_error"' not in body)

code, calls, body = sim_run("blocked")
print("--- C: alert for a blocked run ---\n" + "\n".join(body.splitlines()[:16]) + "\n---")
check("C blocked: run fails with Claude's DIGEST_FAILED line",
      code == 1 and "Error: Claude reported DIGEST_FAILED: step 3" in body)
check("C alert shows Claude's own explanation", "What Claude said:" in body and "WebFetch was refused" in body)
check("C alert lists the blocked commands",
      "Blocked by the allow list (2):" in body and "WebFetch: https://www.example-source.com/" in body
      and "Bash: py -X utf8 scripts/history.py check" in body)
check("C alert is plain text (no JSON)", "{" not in body and '"permission_denials"' not in body)

# ---- D. live trust checks (real Claude)
if LIVE:
    for h in list(rd.log.handlers):
        rd.log.removeHandler(h)
    rd.setup_logging("israeli-credit")
    run = rd.Run(Namespace(market="israeli-credit", dry_run=True, week=None, simulate=None,
                           retry_wait_seconds=None), tmp / "x.log")
    try:
        run.trust_check(cwd=REAL_ROOT)
        check("D live: trust check passes in this folder", True)
    except rd.RunFailed as exc:
        print("D this folder:", exc, exc.details)
        check("D live: trust check passes in this folder", False)
    untrusted = Path(tempfile.mkdtemp(prefix="untrusted_"))
    (untrusted / ".claude").mkdir()
    shutil.copy(ROOT / ".claude" / "settings.json", untrusted / ".claude" / "settings.json")
    try:
        run.trust_check(cwd=untrusted)
        check("D live: trust check fails in an untrusted folder", False)
    except rd.RunFailed as exc:
        print("D untrusted folder:", exc)
        print("   " + "\n   ".join(exc.details))
        check("D live: trust check fails in an untrusted folder, with the trust message",
              "does not trust this folder" in str(exc))
    shutil.rmtree(untrusted, ignore_errors=True)
else:
    print("D live trust checks skipped (run with --live; uses two small Claude requests)")

shutil.rmtree(tmp, ignore_errors=True)
print("=== Claude-output test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
