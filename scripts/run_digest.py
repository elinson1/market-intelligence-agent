"""
run_digest.py - the weekly digest run, started by Windows Task Scheduler
(Sunday 08:00) or by hand. It covers the last complete week, Sunday to Saturday.

Steps:
  0. Check internet access (smtp.gmail.com:465). Offline: check again every
     30 minutes, for up to 12 hours, then fail.
  1. Run the collector (scripts/collect_news.py).
  2. Run Claude Code non-interactively:  claude -p "/digest <id> week=<week> collected"
     Claude builds, verifies and records the digest (.claude/commands/digest.md).
  3. Check the result independently: digest file exists, verify passes, history recorded.
  4. Send the digest with send_email.py (--dry-run: save a .eml in logs/ instead).
     Offline at this point: wait up to 2 hours; after that the catch-up sends it.

Failures are handled here, not by Claude, so an alert goes out even if Claude fails:
  - Usage limit: "waiting" alert, wait until the limit resets (or 3 hours if the
    reset time is not given), retry; at most 2 retries. Then a "failed" alert.
  - Any other failure (offline, collector, Claude error, verify, history, sending):
    "failed" alert with the log. Never skips a week silently.
  - A "failed" alert that cannot be sent (e.g. offline) is saved as
    logs/ALERT_NOT_SENT_<id>_<time>.txt, and the catch-up sends it later.
  - The same week's digest is never sent twice (markets/<id>/digests/run_state.json).
    If a run built the digest but sending failed, the next run or the catch-up
    only sends it.
  - Every wait is capped so the run ends, with an alert, before the task's
    32-hour time limit.

Catch-up (catch_up(), run by the daily collector task after collecting, or by hand
with --catch-up): if online and no digest run is in progress, sends any digest that
was built but not sent (built in the last 8 days) and every ALERT_NOT_SENT file,
marked "DELAYED"; each file is deleted only after its alert is sent.

Usage (Windows, from the project root):
    py scripts/run_digest.py --market israeli-credit
    py scripts/run_digest.py --market israeli-credit --dry-run
    py scripts/run_digest.py --market israeli-credit --catch-up [--dry-run]
Options:
    --week YYYY-MM-DD    cover another week (default: the last complete week)
    --simulate KIND      test a path without Claude, the collector or real email:
                         usage-limit, usage-limit-once, collector, claude-error,
                         verify, send-error, offline, offline-once, ok.
                         Always a dry run; changes no state.
    --retry-wait-seconds N   wait N seconds instead of 30 minutes / the usage-limit
                         reset (testing only)
    --no-record          test runs only, with --dry-run: nothing is written to
                         run_state.json or news_history.csv (the history record step
                         refuses to write); the .eml and run note are still produced

A market whose config.yaml has "setup_status: draft" (a /new-market set-up Michael has
not approved yet) runs only with --dry-run (or --simulate): anything else stops with
exit code 2 before any work, and no alert is sent.

Every run is logged in logs/run_digest_<id>_<date>_<time>.log, Claude's output in
logs/claude_<id>_<date>_<time>_try<n>.txt.

Exit codes: 0 sent (or saved in dry run) or already sent, 1 failed and the alert
went out, 2 failed and the alert could not be sent (saved for the catch-up).
"""

import argparse
import csv
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_news import ROOT, load_config  # noqa: E402
from history import previous_week_start  # noqa: E402
import netcheck  # noqa: E402
import send_email  # noqa: E402
import winconsole  # noqa: E402

LOG_DIR = ROOT / "logs"
CLAUDE_EXE_CANDIDATES = [
    Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "claude.exe",
    Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd",
]
CLAUDE_TIMEOUT = 2 * 60 * 60       # seconds; a normal digest takes well under an hour
MAX_RETRIES = 2                    # usage-limit retries after the first try
DEFAULT_WAIT = 3 * 60 * 60         # when Claude does not say when the limit resets
RESET_MARGIN = 5 * 60              # wait a little past the reset time
MAX_WAIT = 12 * 60 * 60            # never wait longer than this for one retry
OFFLINE_INTERVAL = 30 * 60         # offline: check again every 30 minutes
OFFLINE_MAX_START = 12 * 60 * 60   # ...for up to 12 hours before starting
OFFLINE_MAX_SEND = 2 * 60 * 60     # ...for up to 2 hours before sending (then the catch-up)
RUN_DEADLINE = 31 * 60 * 60        # end the run, with an alert, before the 32-hour task limit
LOCK_STALE = 34 * 60 * 60          # a lock older than this is left over from a killed run
CATCH_UP_MAX_AGE = 8               # days: older unsent digests are not sent by the catch-up
USAGE_LIMIT_RE = re.compile(
    r"usage limit|limit reached|hit your (?:usage )?limit|out of (?:extra )?usage|"
    r"rate[ _-]?limit", re.I)
SIMULATIONS = ("usage-limit", "usage-limit-once", "collector", "claude-error",
               "verify", "send-error", "offline", "offline-once", "untrusted", "blocked", "ok")
# Claude Code's warning (on its error output) when the folder is not trusted; the
# allow list is then ignored, every allowed command is refused, and it still exits 0
TRUST_RE = re.compile(r"has not been trusted|Ignoring \d+ permissions\.allow entr", re.I)
TRUST_PROMPT = ("Trust check, do nothing else. Using the Bash tool, run exactly: "
                "py scripts/history.py week --market {market} . Do not retry and do not use "
                "other tools. Reply with its output only.")
# Shared by all markets: only one market's Claude part (trust check, collector,
# /digest run) at a time; another market's run waits for it
CLAUDE_LOCK = ROOT / "markets" / "claude_run.lock"
CLAUDE_LOCK_POLL = 60              # seconds between checks while waiting

log = logging.getLogger("run_digest")


class RunFailed(Exception):
    """A failure that ends the run with a 'failed' alert. details: plain-text lines for
    the alert (what Claude said, blocked commands, warnings, what to do)."""

    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = list(details or [])


# ---------------------------------------------------------------- helpers

def setup_logging(market, name="run_digest"):
    LOG_DIR.mkdir(exist_ok=True)
    path = LOG_DIR / f"{name}_{market}_{datetime.now():%Y%m%d_%H%M%S}.log"
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(path, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if sys.stdout is not None:  # no console under pyw.exe: log file only
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)
    return path


def find_claude():
    for p in CLAUDE_EXE_CANDIDATES:
        if p.exists():
            return str(p)
    found = shutil.which("claude")
    if found:
        return found
    raise RunFailed("Claude Code (claude.exe) not found. Checked: "
                    + ", ".join(str(p) for p in CLAUDE_EXE_CANDIDATES))


NO_RECORD_ENV = "MARKET_AGENT_NO_RECORD"   # set for Claude's run: history.py record refuses to write
NO_RECORD_NOTE = "Test run: no-record (history and run state untouched)"

# Claude's own sign-in for unattended runs: a one-year token from `claude setup-token`,
# kept in .env with its end date. Without it (or past the date) Claude uses the normal
# login of this PC. The token is given to Claude only and never written to a log.
TOKEN_KEY = "CLAUDE_CODE_OAUTH_TOKEN"
TOKEN_EXPIRES_KEY = "CLAUDE_CODE_OAUTH_TOKEN_EXPIRES"   # YYYY-MM-DD
TOKEN_WARN_DAYS = 30               # alert email with every weekly run from this many days before


def claude_token(today=None):
    """(token to use or "", days left or None, note for the log). Days left is None when
    there is no token or no readable end date; a token past its end date is not used."""
    env = send_email.read_env()
    token = env.get(TOKEN_KEY, "").strip()
    if not token:
        return "", None, "normal login of this PC (no token in .env)"
    raw = env.get(TOKEN_EXPIRES_KEY, "").strip()
    try:
        left = (date.fromisoformat(raw) - (today or date.today())).days
    except ValueError:
        return token, None, f"token from .env ({TOKEN_EXPIRES_KEY} missing or not YYYY-MM-DD: no warning before it ends)"
    if left < 0:
        return "", left, f"normal login of this PC (the token in .env ended on {raw})"
    return token, left, f"token from .env (ends {raw}, {left} days left)"


def run_claude(cmd, timeout=None, cwd=None, no_record=False):
    """Runs Claude with the token from .env, if there is one. Returns (exit code, output,
    error output), with the token blanked out should it ever appear in them."""
    env = {k: v for k, v in os.environ.items() if k.upper() != NO_RECORD_ENV}
    if no_record:
        env[NO_RECORD_ENV] = "1"
    token = claude_token()[0]
    if token:
        env[TOKEN_KEY] = token
    code, out, err = run_cmd(cmd, timeout=timeout, cwd=cwd, env=env, split=True)
    if token:
        out, err = out.replace(token, "<token>"), err.replace(token, "<token>")
    return code, out, err


def run_cmd(cmd, timeout=None, cwd=None, split=False, env=None):
    """Runs a command (from the project root unless cwd is given). Returns
    (exit code, output and errors together), or with split=True
    (exit code, output, error output) so Claude's JSON is never mixed with warnings."""
    if env is None:  # every other run: a leftover no-record variable never reaches a child
        env = {k: v for k, v in os.environ.items() if k.upper() != NO_RECORD_ENV}
    try:
        r = subprocess.run(cmd, cwd=cwd or ROOT, capture_output=True, text=True, encoding="utf-8", env=env,
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                           creationflags=winconsole.NO_WINDOW)  # no pop-up window
    except subprocess.TimeoutExpired:
        raise RunFailed(f"timed out after {timeout // 60} minutes: {' '.join(cmd[:3])}")
    except OSError as exc:
        raise RunFailed(f"could not start {cmd[0]}: {exc}")
    if split:
        return r.returncode, r.stdout or "", r.stderr or ""
    return r.returncode, (r.stdout or "") + (("\n" + r.stderr) if r.stderr else "")


def denial_lines(result):
    """'Tool: target' for each call Claude Code refused (permission_denials in its JSON)."""
    out = []
    for d in (result or {}).get("permission_denials") or []:
        ti = d.get("tool_input") or {}
        target = next((ti[k] for k in ("command", "url", "file_path", "path", "pattern", "query")
                       if ti.get(k)), None)
        if target is None:
            target = ", ".join(f"{k}={v}" for k, v in ti.items())
        out.append(f"{d.get('tool_name', '?')}: {str(target)[:200]}")
    return list(dict.fromkeys(out))


def claude_details(text, result, stderr, n=6):
    """Alert lines in plain text: the end of Claude's reply, the refused calls, warnings."""
    details = []
    said = [ln.strip() for ln in (text or "").splitlines() if ln.strip()][-n:]
    if said:
        details += ["What Claude said:"] + ["    " + ln[:300] for ln in said]
    blocked = denial_lines(result)
    if blocked:
        details += [f"Blocked by the allow list ({len(blocked)}):"] + ["    " + b for b in blocked]
    warnings = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()][:5]
    if warnings:
        details += ["Claude Code warnings:"] + ["    " + w[:400] for w in warnings]
    return details


def last_lines(text, n=10):
    return "\n".join(text.strip().splitlines()[-n:])


def seconds_until_reset(text, now=None):
    """Wait time from Claude's usage-limit message, or None if it gives no reset time.
    Handles "...limit reached|1764583200" (Unix time) and "resets 3pm" / "resets at 15:30"."""
    now = now or datetime.now()
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        reset = datetime.fromtimestamp(int(m.group(1)))
    else:
        m = re.search(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)?", text, re.I)
        if not m:
            return None
        hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            return None
        reset = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if reset <= now:
            reset += timedelta(days=1)
    wait = (reset - now).total_seconds() + RESET_MARGIN
    return int(min(max(wait, RESET_MARGIN), MAX_WAIT))


def parse_claude_json(out):
    """Claude's --output-format json result object, or None if the output is not JSON
    (e.g. a plain usage-limit message)."""
    text = out.strip()
    for candidate in (text, text.splitlines()[-1] if text else ""):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


# ---------------------------------------------------------------- state (no double sends)

class State:
    """markets/<id>/digests/run_state.json: per week, when the digest was built and sent."""

    def __init__(self, market, enabled=True):
        self.path = ROOT / "markets" / market / "digests" / "run_state.json"
        self.enabled = enabled
        self.data = {}
        if enabled and self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8") or "{}")

    def week(self, wk):
        return self.data.setdefault(wk, {})

    def save(self):
        if not self.enabled:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


def pid_alive(pid):
    """True if a process with this id is running (Windows; elsewhere assume yes)."""
    if sys.platform != "win32":
        return True
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
    k32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


class ClaudeLock:
    """Lock shared by all markets around the Claude part of a digest run. A run that
    finds another market's run in its Claude part waits (and logs it) instead of
    running Claude in parallel. A lock whose process has ended, or older than
    LOCK_STALE, is left over from a killed run and is taken over."""

    def __init__(self, market, path=None):
        self.market, self.path, self.held = market, path or CLAUDE_LOCK, False

    def holder(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def acquire(self, max_wait, poll=CLAUDE_LOCK_POLL, logger=None):
        lg = logger or log
        waited, announced = 0, False
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({"market": self.market, "pid": os.getpid(),
                               "since": datetime.now().isoformat(timespec="seconds")}, f)
                self.held = True
                if announced:
                    lg.info("Claude lock free after %s; going on", netcheck._fmt(waited))
                return
            except FileExistsError:
                pass
            h = self.holder() or {}
            age = time.time() - self.path.stat().st_mtime if self.path.exists() else 0
            if not h.get("pid") or not pid_alive(h["pid"]) or age > LOCK_STALE:
                lg.warning("Claude lock left over from a %s run (pid %s, since %s) that is no longer "
                           "running; taking it over", h.get("market", "?"), h.get("pid", "?"),
                           h.get("since", "?"))
                self.path.unlink(missing_ok=True)
                continue
            if waited >= max_wait:
                raise RunFailed(f"the {h.get('market')} digest run has been in its Claude part since "
                                f"{h.get('since')}; waited {netcheck._fmt(waited)}, not running in parallel")
            if not announced:
                lg.info("Waiting for the %s digest run to finish its Claude part (since %s, pid %s); "
                        "checking every %s", h.get("market"), h.get("since"), h.get("pid"),
                        netcheck._fmt(poll))
                announced = True
            time.sleep(poll)
            waited += poll

    def release(self):
        if self.held:
            h = self.holder() or {}
            if h.get("pid") == os.getpid():
                self.path.unlink(missing_ok=True)
            self.held = False


def latest_digest(market):
    """(week, digest date) of the market's latest digest, for simulations."""
    ddir = ROOT / "markets" / market / "digests"
    dates = sorted(p.name[:10] for p in ddir.glob("*_digest.html"))
    if not dates:
        raise RunFailed(f"simulation needs an existing digest in {ddir.relative_to(ROOT)}")
    d = dates[-1]
    state = State(market)
    week = next((wk for wk, st in state.data.items() if st.get("digest_date") == d), None)
    if week is None:  # not in the run state: the week before the digest date
        week = previous_week_start(load_config(market), today=date.fromisoformat(d)).isoformat()
    return week, d


def lock_path(market):
    return ROOT / "markets" / market / "digests" / "run_digest.lock"


def lock_active(market):
    """True while a digest run is in progress (a lock younger than LOCK_STALE)."""
    p = lock_path(market)
    return p.exists() and time.time() - p.stat().st_mtime < LOCK_STALE


# ---------------------------------------------------------------- unsent alerts

def save_unsent_alert(market, kind, reason, kw, log_path, week):
    """Writes logs/ALERT_NOT_SENT_<id>_<time>.txt; the catch-up sends it later.
    The last line (DATA: {...}) holds what is needed to send it."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    note = LOG_DIR / f"ALERT_NOT_SENT_{market}_{stamp}.txt"
    data = {"kind": kind, "market": market, "week": week, "log_path": str(log_path),
            "created": datetime.now().isoformat(timespec="seconds"),
            **{k: v for k, v in kw.items() if v is not None}}
    note.write_text(
        f"A '{kind}' alert could not be sent.\nReason: {reason}\nRun log: {log_path}\n"
        f"The catch-up (daily collector run) sends it when the PC is back online,\n"
        f"then deletes this file.\nDATA: {json.dumps(data)}\n", encoding="utf-8")
    return note


def read_unsent_alert(path):
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("DATA: "):
            return json.loads(line[6:])
    # a file without DATA (older format): still send a failed alert with its text
    return {"kind": "failed", "error": path.read_text(encoding="utf-8", errors="replace").strip(),
            "created": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")}


# ---------------------------------------------------------------- catch-up

def catch_up(market, logger=None, dry_run=False, check=None):
    """Sends a built-but-unsent digest and the unsent alerts, if online and no
    digest run is in progress. Dry run: saves .eml files, changes and deletes nothing.
    Always logs a start line and a result line. Returns a dict of what it did."""
    lg = logger or log
    lg.info("Catch-up: start%s", " (dry run)" if dry_run else "")
    started = time.monotonic()
    done = {"digests": [], "alerts": [], "kept": [], "skipped": None}
    try:
        _catch_up(market, lg, dry_run, check, done)
    except Exception as exc:
        done["skipped"] = f"error: {type(exc).__name__}: {exc}"
    secs = time.monotonic() - started
    if done["skipped"]:
        lg.warning("Catch-up: result: nothing sent (%s) [%.0f s]", done["skipped"], secs)
    else:
        lg.info("Catch-up: result: %d digest(s) and %d alert(s) %s, %d alert(s) kept for next time "
                "[%.0f s]", len(done["digests"]), len(done["alerts"]),
                "saved as .eml" if dry_run else "sent", len(done["kept"]), secs)
    return done


def _catch_up(market, lg, dry_run, check, done):
    pending_alerts = sorted(LOG_DIR.glob(f"ALERT_NOT_SENT_{market}_*.txt"))
    state = State(market)
    pending_weeks = []
    for wk, st in sorted(state.data.items()):
        if not st.get("digest_date") or st.get("sent_at") or st.get("mode") == "dry-run":
            continue
        if not (ROOT / st.get("digest_path", "")).exists():
            continue
        built = datetime.fromisoformat(st.get("built_at", st["digest_date"]))
        if datetime.now() - built > timedelta(days=CATCH_UP_MAX_AGE):
            lg.warning("Catch-up: digest for week %s was built on %s and never sent; too old to "
                       "send now", wk, st["digest_date"])
            continue
        pending_weeks.append(wk)
    if not pending_weeks and not pending_alerts:
        lg.info("Catch-up: nothing waiting to be sent")
        return
    lg.info("Catch-up: %d unsent digest(s), %d unsent alert(s)", len(pending_weeks), len(pending_alerts))
    if lock_active(market):
        lg.info("Catch-up: a digest run is in progress; leaving it to that run")
        done["skipped"] = "run in progress"
        return
    lg.info("Catch-up: checking internet access (smtp.gmail.com:465, at most 15 s)")
    if not (check or netcheck.is_online)(*netcheck.GMAIL_SMTP):
        lg.warning("Catch-up: offline (smtp.gmail.com does not answer); will try at the next run")
        done["skipped"] = "offline"
        return

    for wk in pending_weeks:
        st = state.week(wk)
        try:
            path = send_email.send_digest(market, st["digest_date"], dry_run=dry_run)
        except send_email.EmailError as exc:
            lg.error("Catch-up: could not send the digest for week %s: %s", wk, exc)
            continue
        done["digests"].append(wk)
        if dry_run:
            lg.info("Catch-up (dry run): digest for week %s saved to %s", wk, path)
            continue
        st.update(sent_at=datetime.now().isoformat(timespec="seconds"), sent_by="catch-up")
        state.save()
        lg.info("Catch-up: digest for week %s sent", wk)

    for note in pending_alerts:
        try:
            data = read_unsent_alert(note)
        except (OSError, json.JSONDecodeError) as exc:
            lg.error("Catch-up: cannot read %s: %s; left in place", note.name, exc)
            done["kept"].append(note.name)
            continue
        extra = []
        wk = data.get("week")
        if wk and state.data.get(wk, {}).get("sent_at"):
            extra.append(f"Since then, the digest for the week starting {wk} has been sent "
                         f"({state.data[wk].get('sent_by', 'digest run')}).")
        try:
            path = send_email.send_alert(
                market, data.get("kind", "failed"), error=data.get("error"),
                retry_at=data.get("retry_at"), attempt=data.get("attempt"),
                log_path=data.get("log_path"), dry_run=dry_run,
                delayed_from=data.get("created"), extra_lines=extra, details=data.get("details"))
        except send_email.EmailError as exc:
            lg.error("Catch-up: could not send %s: %s; left in place", note.name, exc)
            done["kept"].append(note.name)
            continue
        done["alerts"].append(note.name)
        if dry_run:
            lg.info("Catch-up (dry run): %s saved to %s; file kept", note.name, path)
        else:
            note.unlink()
            lg.info("Catch-up: %s sent, file deleted", note.name)


# ---------------------------------------------------------------- the run

class Run:
    def __init__(self, args, log_path):
        self.args = args
        self.market = args.market
        self.sim = args.simulate
        self.dry_run = args.dry_run or bool(self.sim)
        self.log_path = log_path
        self.no_record = bool(getattr(args, "no_record", False))
        # simulations and no-record test runs never read or write run_state.json
        self.state = State(self.market, enabled=not self.sim and not self.no_record)
        self.retry_wait = args.retry_wait_seconds
        self.stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.started = time.monotonic()
        self.week = None
        self.sim_date = None
        self.offline_check = None
        if self.sim in ("offline", "offline-once"):
            self.offline_check = netcheck.offline_checker("always" if self.sim == "offline" else "once")

    def time_left(self):
        return RUN_DEADLINE - (time.monotonic() - self.started)

    # -- alerts
    def alert(self, kind, **kw):
        if self.no_record:  # test run: no alert email, no .eml, nothing saved for the catch-up
            log.warning("Alert '%s' not sent (no-record test run, alerts off): %s", kind,
                        kw.get("error") or kw.get("retry_at") or "")
            return True
        try:
            if self.offline_check and not self.offline_check(*netcheck.GMAIL_SMTP):
                raise send_email.EmailError("Sending failed: offline (simulated)", code=3)
            path = send_email.send_alert(self.market, kind, log_path=str(self.log_path),
                                         dry_run=self.dry_run, **kw)
            log.info("Alert '%s' %s", kind, f"saved to {path}" if path else "sent")
            return True
        except send_email.EmailError as exc:
            log.critical("Could not send the '%s' alert: %s", kind, exc)
            if kind == "failed":
                note = save_unsent_alert(self.market, kind, exc, kw, self.log_path, self.week)
                log.critical("Saved %s; the catch-up sends it when the PC is back online", note)
            else:  # a 'waiting' alert is only news while waiting; the outcome alert follows
                log.warning("Not saved for the catch-up: only 'failed' alerts are sent late")
            return False

    # -- step 0 and before sending
    def wait_online(self, max_wait, what):
        interval = self.retry_wait if self.retry_wait is not None else OFFLINE_INTERVAL
        if self.retry_wait is not None:  # tests: same number of checks, shorter waits
            max_wait = interval * (max_wait // OFFLINE_INTERVAL)
        max_wait = int(min(max_wait, max(self.time_left() - 60, 0)))
        if self.sim and not self.offline_check:
            return
        if not netcheck.wait_for_internet(*netcheck.GMAIL_SMTP, interval, max_wait, log,
                                          check=self.offline_check):
            raise RunFailed(f"offline: no internet access for {netcheck._fmt(max_wait)} {what}")

    # -- step 1
    def collect(self):
        if self.sim == "collector":
            code, out = 2, ("ERROR: every fetch failed. See logs/collect_simulated.log "
                            "(simulated collector failure)")
        elif self.sim:
            log.info("Simulation: collector skipped")
            return
        else:
            code, out = run_cmd([sys.executable, "scripts/collect_news.py", "--market", self.market,
                                 "--no-catch-up"], timeout=4 * 60 * 60)
        log.info("Collector exit %s\n%s", code, last_lines(out))
        if code == 4:
            raise RunFailed(f"collector offline: {last_lines(out, 1)}")
        if code != 0:
            raise RunFailed(f"collector failed (exit {code}): {last_lines(out, 3)}")

    def token_check(self):
        """Logs which sign-in Claude uses; emails a warning when the token ends soon or has ended."""
        if self.sim:
            return
        _, left, note = claude_token()
        log.info("Claude sign-in: %s", note)
        if left is not None and left <= TOKEN_WARN_DAYS:
            self.alert("token", error=(f"ends in {left} days" if left >= 0 else
                                       "has ended; Claude now uses the normal login of this PC"))

    # -- step 2
    def trust_failure(self, stderr):
        said = [ln.strip() for ln in stderr.splitlines() if TRUST_RE.search(ln)][:3]
        return RunFailed(
            "Claude Code does not trust this folder, so the allow list in .claude/settings.json "
            "is ignored and the digest cannot run.",
            ["What to do:",
             f'    Set-Location "{ROOT}"; & "{CLAUDE_EXE_CANDIDATES[0]}"',
             "    Accept the trust dialog, type /exit, then rerun:",
             f"    py scripts/run_digest.py --market {self.market}",
             "Claude Code said:"] + ["    " + ln[:400] for ln in said])

    def trust_check(self, cwd=None):
        """One short Claude run of an allowed command: fails at once if the folder is not
        trusted or the allow list is not applied. A usage limit here is left to the real run."""
        if self.sim and self.sim != "untrusted":
            return
        if self.sim == "untrusted":
            cmd_text = f"py scripts/history.py week --market {self.market}"
            code, out, err = 0, json.dumps({
                "type": "result", "is_error": False, "result": "REFUSED",
                "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": cmd_text}}]}), (
                "Ignoring 33 permissions.allow entries from .claude/settings.json: this workspace "
                "has not been trusted. Run Claude Code interactively here once and accept the trust "
                "dialog (simulated)")
        else:
            cmd = [find_claude(), "-p", TRUST_PROMPT.format(market=self.market),
                   "--output-format", "json", "--permission-mode", "dontAsk"]
            log.info("Trust check: claude -p (one allowed command), folder %s", cwd or ROOT)
            code, out, err = run_claude(cmd, timeout=10 * 60, cwd=cwd)
        if TRUST_RE.search(err):
            raise self.trust_failure(err)
        result = parse_claude_json(out)
        text = str(result.get("result", "")) if result else out
        if (code != 0 or not result or result.get("is_error")) and USAGE_LIMIT_RE.search(out + err):
            log.warning("Trust check hit the Claude usage limit; the real run handles it")
            return
        details = claude_details(text, result, err)
        if code != 0 or not result or result.get("is_error"):
            raise RunFailed(f"trust check: Claude failed (exit {code})", details)
        if any("history.py week" in b for b in denial_lines(result)):
            raise RunFailed("the allow list in .claude/settings.json is not applied: Claude Code "
                            "refused an allowed command", details)
        if not re.search(r"\b20\d\d-\d\d-\d\d\b", text):
            raise RunFailed("trust check: Claude did not run the allowed check command", details)
        log.info("Trust check passed: folder trusted, allow list applied")

    def claude_once(self, week, attempt):
        """Returns (exit code, output, error output)."""
        prompt = f"/digest {self.market} week={week} collected" + (" no-record" if self.no_record else "")
        if self.sim:
            limit = self.sim == "usage-limit" or (self.sim == "usage-limit-once" and attempt == 0)
            if limit:
                return 1, "Claude AI usage limit reached|" + str(int(time.time()) + 3 * 3600), ""
            if self.sim == "claude-error":
                return 1, "API Error: 500 Internal server error (simulated)", ""
            if self.sim == "blocked":
                return 0, json.dumps({
                    "type": "result", "is_error": False,
                    "result": ("Steps 1 and 2 done.\nI could not open the two source "
                               "pages: WebFetch was refused for both.\nWithout an opened source no "
                               "Top news item can be confirmed, so I stopped.\n"
                               "DIGEST_FAILED: step 3, no page could be opened (simulated)"),
                    "permission_denials": [
                        {"tool_name": "WebFetch",
                         "tool_input": {"url": "https://www.example-source.com/news/article-1001565000",
                                        "prompt": "facts"}},
                        {"tool_name": "Bash",
                         "tool_input": {"command": "py -X utf8 scripts/history.py check --market "
                                                   + self.market}}]}), ""
            return 0, json.dumps({"type": "result", "subtype": "success", "is_error": False,
                                  "result": f"Simulated run.\nDIGEST_OK markets/{self.market}/"
                                            f"digests/{self.sim_date}_digest.html"}), ""
        cmd = [find_claude(), "-p", prompt, "--output-format", "json",
               "--permission-mode", "dontAsk"]   # allow list only: no auto-approval, no prompts
        log.info("Starting Claude: %s", " ".join(cmd[1:]))
        code, out, err = run_claude(cmd, timeout=int(min(CLAUDE_TIMEOUT, max(self.time_left() - 600, 60))),
                                    no_record=self.no_record)
        (LOG_DIR / f"claude_{self.market}_{self.stamp}_try{attempt + 1}.txt").write_text(
            out + (f"\n--- error output ---\n{err}" if err.strip() else ""), encoding="utf-8")
        return code, out, err

    def build(self, week, digest_date):
        for attempt in range(MAX_RETRIES + 1):
            code, out, err = self.claude_once(week, attempt)
            if TRUST_RE.search(err):
                raise self.trust_failure(err)
            result = parse_claude_json(out)
            if result is not None:
                text, is_error = str(result.get("result", "")), bool(result.get("is_error"))
            else:
                text, is_error = out, code != 0
            log.info("Claude exit %s, is_error=%s, last lines:\n%s", code, is_error, last_lines(text, 5))
            details = claude_details(text, result, err)

            if (code != 0 or is_error) and USAGE_LIMIT_RE.search(out + err):
                if attempt < MAX_RETRIES:
                    wait = self.retry_wait if self.retry_wait is not None else \
                        (seconds_until_reset(out) or DEFAULT_WAIT)
                    # leave time for Claude (2 h), sending and the alert before the task limit
                    if not self.sim and wait > self.time_left() - CLAUDE_TIMEOUT - OFFLINE_MAX_SEND:
                        raise RunFailed("Claude usage limit reached and not enough time left "
                                        "before the task's 32-hour limit to wait for the reset: "
                                        + last_lines(text, 1), details)
                    retry_at = datetime.now() + timedelta(seconds=wait)
                    log.warning("Usage limit reached; retry %d of %d at %s", attempt + 1, MAX_RETRIES,
                                retry_at.strftime("%d %b %Y %H:%M"))
                    self.alert("waiting", retry_at=retry_at.strftime("%d %b %Y %H:%M"),
                               attempt=attempt + 1, error=last_lines(text, 1))
                    time.sleep(wait)
                    continue
                raise RunFailed(f"Claude usage limit still reached after {MAX_RETRIES} retries: "
                                f"{last_lines(text, 1)}", details)
            if code != 0 or is_error:
                raise RunFailed(f"Claude failed (exit {code}): {last_lines(text, 1)}", details)
            status = [ln for ln in text.splitlines() if ln.startswith(("DIGEST_OK", "DIGEST_FAILED"))]
            if not status:
                raise RunFailed("Claude finished without a DIGEST_OK line", details)
            if status[-1].startswith("DIGEST_FAILED"):
                raise RunFailed(f"Claude reported {status[-1]}", details)
            blocked = denial_lines(result)
            if blocked:
                log.warning("Blocked by the allow list during the run (the digest still finished):\n  %s",
                            "\n  ".join(blocked))
            return
        raise RunFailed("Claude did not finish")  # not reached

    def test_digest(self):
        """A --no-record run's digest is in digests/test/ (simulations reuse a real one)."""
        return self.no_record and not self.sim

    # -- step 3
    def check_result(self, week, digest_date):
        ddir = ROOT / "markets" / self.market / "digests"
        digest = (ddir / "test" if self.test_digest() else ddir) / f"{digest_date}_digest.html"
        if not digest.exists():
            raise RunFailed(f"Claude reported success but {digest.relative_to(ROOT)} does not exist")
        to_verify = digest
        if self.sim:
            # simulations reuse an earlier digest, verified as a copy: items written before a
            # later rule (e.g. "no change" in Deck impact) are left out of the copy; the "verify"
            # simulation adds a made-up link, so verify must fail
            tmpdir = Path(tempfile.mkdtemp(prefix="verify_sim_"))
            to_verify = tmpdir / digest.name
            page = re.sub(r"<li[^>]*>(?:(?!</li>).)*\bno change\b(?:(?!</li>).)*</li>\s*", "",
                          digest.read_text(encoding="utf-8"), flags=re.S | re.I)
            if self.sim == "verify":
                page = page.replace("</ul>", '<li>Made-up story (<a href="https://example.com/made-up">'
                                             'Source</a>)</li></ul>', 1)
            to_verify.write_text(page, encoding="utf-8")
        code, out = run_cmd([sys.executable, "scripts/history.py", "verify", "--market", self.market,
                             "--week", week, "--digest", str(to_verify)])
        log.info("Verify exit %s\n%s", code, last_lines(out, 6))
        if self.sim:
            shutil.rmtree(to_verify.parent, ignore_errors=True)
        if code != 0:
            raise RunFailed(f"verify failed: {last_lines(out, 3)}")
        if self.no_record:
            if not self.sim and NO_RECORD_NOTE not in digest.read_text(encoding="utf-8"):
                raise RunFailed(f"no-record run: the run note does not say '{NO_RECORD_NOTE}'")
            log.info("No-record test run: history not recorded, by design")
            return digest
        hist = ROOT / "markets" / self.market / "news_history.csv"
        with open(hist, encoding="utf-8-sig", newline="") as f:
            n = sum(1 for r in csv.DictReader(f) if r.get("digest_date") == digest_date)
        if n == 0:
            raise RunFailed(f"history not recorded for digest date {digest_date}")
        log.info("History has %d rows marked as used in the %s digest", n, digest_date)
        return digest

    # -- step 4
    def send(self, digest_date):
        self.wait_online(OFFLINE_MAX_SEND, "before sending; the catch-up will send the digest later")
        if self.sim == "send-error":
            raise RunFailed("sending failed: Gmail refused the sign-in (simulated)")
        try:
            path = send_email.send_digest(self.market, digest_date, dry_run=self.dry_run,
                                          test=self.test_digest())
        except send_email.EmailError as exc:
            raise RunFailed(f"sending failed: {exc}")
        log.info("Digest %s", f"saved to {path} (dry run, not sent)" if path else "sent")

    def main(self):
        cfg = load_config(self.market)
        if self.sim:
            week, digest_date = latest_digest(self.market)
            self.sim_date = digest_date
        else:
            week = self.args.week or previous_week_start(cfg).isoformat()
            digest_date = date.today().isoformat()
        self.week = week
        log.info("=== run_digest start: market=%s week=%s (Sunday to Saturday) dry_run=%s%s%s",
                 self.market, week, self.dry_run, f" SIMULATION={self.sim}" if self.sim else "",
                 " NO-RECORD (history and run state untouched; alerts off, log only)"
                 if self.no_record else "")
        st = self.state.week(week)
        if st.get("sent_at"):
            log.info("The digest for week %s was already sent on %s; nothing to do",
                     week, st["sent_at"])
            return 0
        if not self.dry_run:
            send_email.email_settings(need_password=True)  # stop early if we cannot even alert
        self.wait_online(OFFLINE_MAX_START, "at the start of the run")
        self.token_check()

        if st.get("digest_date") and (ROOT / st.get("digest_path", "")).exists():
            digest_date = st["digest_date"]
            log.info("Digest for week %s already built on %s; sending it only", week, digest_date)
        else:
            lock = ClaudeLock(self.market)
            poll = self.retry_wait if self.retry_wait is not None else CLAUDE_LOCK_POLL
            lock.acquire(max_wait=max(int(self.time_left() - 3 * CLAUDE_TIMEOUT), 0), poll=poll)
            try:
                self.trust_check()
                self.collect()
                self.build(week, digest_date)
            finally:
                lock.release()
            digest = self.check_result(week, digest_date)
            st.update(digest_date=digest_date, digest_path=str(digest.relative_to(ROOT)),
                      built_at=datetime.now().isoformat(timespec="seconds"),
                      mode="dry-run" if self.dry_run else "live")
            self.state.save()

        self.send(digest_date)
        key = "dry_run_at" if self.dry_run else "sent_at"
        st[key] = datetime.now().isoformat(timespec="seconds")
        self.state.save()
        log.info("=== run_digest done: week %s %s", week, "saved (dry run)" if self.dry_run else "sent")
        return 0


def draft_config(market):
    """True while the market's config.yaml is an unapproved /new-market draft."""
    p = ROOT / "markets" / market / "config.yaml"
    try:
        import yaml
        return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("setup_status") == "draft"
    except Exception:  # missing or broken config: load_config reports it later
        return False


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Weekly digest run with failure alerts.")
    ap.add_argument("--market", required=True)
    ap.add_argument("--dry-run", action="store_true", help="save emails as .eml in logs/ instead of sending")
    ap.add_argument("--week", help="week start (Sunday) YYYY-MM-DD; default: the last complete week")
    ap.add_argument("--catch-up", action="store_true",
                    help="only send a built-but-unsent digest and unsent alerts")
    ap.add_argument("--simulate", choices=SIMULATIONS, help="test a path (always a dry run)")
    ap.add_argument("--retry-wait-seconds", type=int, help="wait seconds, for testing only")
    ap.add_argument("--no-record", action="store_true",
                    help="test runs only, with --dry-run: write nothing to run_state.json or news_history.csv")
    args = ap.parse_args()
    if args.no_record and not args.dry_run:
        ap.error("--no-record is only allowed together with --dry-run")
    winconsole.errors_to_log_if_no_console(LOG_DIR)
    if not args.dry_run and not args.simulate and draft_config(args.market):
        ap.error(f"markets/{args.market}/config.yaml is a draft (setup_status: draft), not approved by Michael "
                 f"yet: only --dry-run runs are allowed")
    quick_edit = winconsole.disable_quick_edit()

    if args.catch_up:
        setup_logging(args.market, "catch_up")
        catch_up(args.market, dry_run=args.dry_run)
        return 0

    log_path = setup_logging(args.market)
    log.info("Console: %s", quick_edit)
    run = Run(args, log_path)
    lock = lock_path(args.market)
    if not args.simulate:
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}\n", encoding="utf-8")
    try:
        return run.main()
    except send_email.EmailError as exc:  # email settings missing in a real run
        log.critical("Cannot send email: %s", exc)
        run.alert("failed", error=str(exc))  # will fail too, and is saved for the catch-up
        return 2
    except RunFailed as exc:
        log.error("FAILED: %s%s", exc, "".join("\n  " + d for d in exc.details))
        return 1 if run.alert("failed", error=str(exc), details=exc.details or None) else 2
    except Exception as exc:  # anything unexpected still produces an alert
        log.exception("Unexpected error")
        return 1 if run.alert("failed", error=f"{type(exc).__name__}: {exc}") else 2
    finally:
        if not args.simulate:
            lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
