"""Test the Claude token in run_digest.py (CLAUDE_CODE_OAUTH_TOKEN in .env).

Uses a made-up token in a temporary .env; the real .env is never read, Claude is not
started and no email is sent (the alert is a dry run into a temporary folder).

Usage:  py scripts/tests/test_token.py
Exit code 0 if every check passes, 1 otherwise.
"""
import os
import sys
import tempfile
from argparse import Namespace
from datetime import date, timedelta
from email import message_from_bytes, policy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_digest as rd  # noqa: E402
import send_email as se  # noqa: E402

FAKE = "sk-ant-oat01-" + "T3st_" * 12
tmp = Path(tempfile.mkdtemp(prefix="token_"))
se.ENV_PATH = tmp / ".env"
se.LOG_DIR = rd.LOG_DIR = tmp
os.environ.pop(rd.TOKEN_KEY, None)
checks = []


def check(name, good):
    checks.append((name, bool(good)))


def env_file(token=FAKE, days=200, raw=None):
    end = raw if raw is not None else (date.today() + timedelta(days=days)).isoformat()
    se.ENV_PATH.write_text("GMAIL_ADDRESS=a@example.com\n" + (f"{rd.TOKEN_KEY}={token}\n" if token else "")
                           + (f"{rd.TOKEN_EXPIRES_KEY}={end}\n" if end else ""), encoding="utf-8")


# a child process that prints what it got, in place of Claude
CHILD = [sys.executable, "-c",
         "import os,sys; t=os.environ.get('CLAUDE_CODE_OAUTH_TOKEN','NONE'); "
         "print('len', len(t), t); print(os.environ.get('MARKET_AGENT_NO_RECORD','unset'), t, file=sys.stderr)"]

env_file()
code, out, err = rd.run_claude(CHILD)
check("1. Claude gets the token from .env", code == 0 and f"len {len(FAKE)} " in out)
check("2. the token is blanked out of the output and errors", FAKE not in out + err and "<token>" in out and "<token>" in err)
check("3. other child programs do not get the token", "len 4 NONE" in rd.run_cmd(CHILD)[1])
os.environ[rd.NO_RECORD_ENV] = "1"
check("4. a leftover no-record variable is removed", rd.run_claude(CHILD)[2].startswith("unset"))
del os.environ[rd.NO_RECORD_ENV]
check("5. a no-record run passes the variable on", rd.run_claude(CHILD, no_record=True)[2].startswith("1 "))

env_file(token="")
check("6. no token: normal login", "len 4 NONE" in rd.run_claude(CHILD)[1] and rd.claude_token()[1] is None)
env_file(days=-1)
check("7. token past its end date: not used", "len 4 NONE" in rd.run_claude(CHILD)[1])
env_file(raw="31/12/2027")
check("8. unreadable end date: token still used, noted in the log", rd.claude_token()[0] == FAKE and "no warning" in rd.claude_token()[2])

run = rd.Run(Namespace(market="israeli-credit", dry_run=True, week=None, simulate=None, retry_wait_seconds=None),
             tmp / "run.log")
sent = []
run.alert = lambda kind, **kw: sent.append((kind, kw.get("error")))
for days, want in ((31, 0), (30, 1), (0, 1), (-1, 1)):
    env_file(days=days)
    sent.clear()
    run.token_check()
    check(f"9. {days} days left: {'warning' if want else 'no warning'}", len(sent) == want and all(k == "token" for k, _ in sent))

env_file(days=12)
path = se.send_alert("israeli-credit", "token", error="ends in 12 days", dry_run=True)
msg = message_from_bytes(Path(path).read_bytes(), policy=policy.default)
body = msg.get_body(("plain",)).get_content()
check("10. the warning email has the steps and not the token",
      "renew the Claude token" in msg["Subject"] and "ends in 12 days" in body and "setup-token" in body and FAKE not in body)

print("=== Token test ===")
for name, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}")
print(f"  {sum(ok for _, ok in checks)}/{len(checks)} passed")
sys.exit(0 if all(ok for _, ok in checks) else 1)
