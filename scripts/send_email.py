"""
send_email.py - sends the weekly digest and alert emails through Gmail.

Reads from the .env file in the project root (never from this repo's text):
    GMAIL_ADDRESS        the Gmail account that sends
    GMAIL_APP_PASSWORD   a Gmail app password (16 letters; spaces are ignored)
    DIGEST_TO            recipient(s), comma-separated
The password is never printed or written to a log.

Usage (Windows, from the project root):
    py scripts/send_email.py digest --market israeli-credit --date 2026-11-24
    py scripts/send_email.py digest --market israeli-credit --date 2026-11-24 --dry-run
    py scripts/send_email.py alert --market israeli-credit --kind failed --error "text"
    py scripts/send_email.py alert --market israeli-credit --kind waiting --retry-at "2026-11-24 18:00" --attempt 1

--dry-run builds the email and saves it as a .eml file in logs/ instead of sending
(open it in Outlook or Windows Mail to see it). It needs no password.

From Python (run_digest.py will use these):
    send_digest(market_id, digest_date, dry_run=False)            -> path of .eml or None
    send_alert(market_id, kind, error=None, retry_at=None,
               attempt=None, log_path=None, dry_run=False)        -> path of .eml or None
Both raise EmailError with a plain message if something is missing or sending fails.

Exit codes: 0 sent or saved, 1 input error (digest or config missing),
            2 settings missing in .env, 3 sending failed (sign-in or network).
"""

import argparse
import html
import logging
import re
import smtplib
import ssl
import sys
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from html.parser import HTMLParser
from pathlib import Path

try:
    import yaml
except ImportError:
    print("Missing package. Run:  py -m pip install pyyaml")
    sys.exit(1)

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
LOG_DIR = ROOT / "logs"
SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 465
SENDER_NAME = "Market intelligence agent"
ALERT_KINDS = ("failed", "waiting", "token")

log = logging.getLogger("send_email")


class EmailError(Exception):
    """A problem with a plain message for Michael; .code is the exit code."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- settings

def setup_logging():
    LOG_DIR.mkdir(exist_ok=True)
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    fh = logging.FileHandler(LOG_DIR / f"send_email_{datetime.now():%Y%m%d}.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(fh)


def read_env(path=None) -> dict:
    """KEY=VALUE lines; # comments and blank lines ignored; quotes around values removed."""
    path = path or ENV_PATH
    env = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        env[key.strip()] = value
    return env


def email_settings(need_password: bool) -> dict:
    env = read_env()
    s = {
        "address": env.get("GMAIL_ADDRESS", "").strip(),
        "password": env.get("GMAIL_APP_PASSWORD", "").replace(" ", ""),
        "to": [a.strip() for a in env.get("DIGEST_TO", "").split(",") if a.strip()],
    }
    if not need_password:
        return s
    missing = [k for k, v in (("GMAIL_ADDRESS", s["address"]),
                              ("GMAIL_APP_PASSWORD", s["password"]),
                              ("DIGEST_TO", s["to"])) if not v]
    if missing:
        where = ENV_PATH if ENV_PATH.exists() else f"{ENV_PATH} (file not found)"
        raise EmailError(
            f"{', '.join(missing)} not set in {where}.\n"
            f"Copy .env.example to .env and fill it in, or run with --dry-run to build "
            f"the email and save it as a .eml file without sending.", code=2)
    return s


def load_market(market_id: str) -> dict:
    path = ROOT / "markets" / market_id / "config.yaml"
    if not path.exists():
        raise EmailError(f"No config at {path}")
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    name = cfg.get("market_name") or market_id
    # Subject name: "Israeli Credit Market" -> "Israeli Credit"
    cfg["_subject_name"] = re.sub(r"\s+market$", "", name, flags=re.I)
    cfg["_market_name"] = name
    return cfg


# ---------------------------------------------------------------- HTML to plain text

class _TextMaker(HTMLParser):
    """Plain-text version of the digest: headings in capitals, bullets as "- ",
    links written as "Source (https://...)"."""

    BLOCK = {"div", "p", "tr", "table", "ul"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.href, self.skip = [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "style", "script", "title"):
            self.skip += 1
        elif tag == "li":
            self.out.append("\n- ")
        elif tag == "br":
            self.out.append("\n  ")
        elif tag == "a":
            self.href = dict(attrs).get("href")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("head", "style", "script", "title"):
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.href:
            self.out.append(f" ({self.href})")
            self.href = None
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def html_to_text(page: str) -> str:
    tm = _TextMaker()
    tm.feed(page)
    text = "".join(tm.out)
    lines = [ln.rstrip() for ln in text.splitlines()]
    text = "\n".join(ln for ln in lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    # section headings are short lines on their own: write them in capitals
    heads = ("Top news", "New releases", "Also worth knowing", "Deck impact", "Run note")
    for h in heads:
        text = re.sub(rf"(?m)^{re.escape(h)}$", h.upper(), text)
    return text + "\n"


def digest_date_range(page: str):
    """The date range shown under the digest title, e.g. "17 to 24 November 2026"."""
    m = re.search(r"weekly digest\s*</div>\s*<div[^>]*>([^<]+)</div>", page, flags=re.I)
    return html.unescape(m.group(1)).strip() if m else None


# ---------------------------------------------------------------- building and sending

def build_message(sender, to, subject, text, page_html=None) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((SENDER_NAME, sender))
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=(sender.split("@")[-1] if "@" in sender else "localhost"))
    msg.set_content(text, charset="utf-8")
    if page_html:
        msg.add_alternative(page_html, subtype="html", charset="utf-8")
    return msg


def save_eml(msg: EmailMessage, name: str) -> Path:
    LOG_DIR.mkdir(exist_ok=True)
    path = LOG_DIR / name
    path.write_bytes(msg.as_bytes())
    return path


def smtp_send(msg: EmailMessage, s: dict):
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(),
                              timeout=60) as smtp:
            smtp.login(s["address"], s["password"])
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise EmailError(
            "Gmail refused the sign-in. Check GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env "
            "(it must be an app password, not the normal Gmail password).", code=3) from None
    except (smtplib.SMTPException, OSError) as exc:
        detail = str(exc).replace(s["password"], "***") if s["password"] else str(exc)
        raise EmailError(f"Sending failed: {type(exc).__name__}: {detail}", code=3) from None


def _deliver(msg, s, dry_run, eml_name, what):
    if dry_run:
        path = save_eml(msg, eml_name)
        log.info("DRY RUN %s: saved %s (not sent) subject=%r to=%s",
                 what, path.name, msg["Subject"], msg["To"])
        return path
    smtp_send(msg, s)
    log.info("SENT %s: subject=%r to=%s", what, msg["Subject"], msg["To"])
    return None


def _placeholders(s):
    """Dry runs work before .env is filled in: show placeholders instead."""
    return (s["address"] or "gmail-address-not-set@example.invalid",
            s["to"] or ["digest-to-not-set@example.invalid"])


def send_digest(market_id: str, digest_date: str, dry_run=False, test=False):
    """test: a --no-record test digest, in digests/test/ (dry runs only)."""
    setup_logging()
    cfg = load_market(market_id)
    ddir = ROOT / "markets" / market_id / "digests"
    path = (ddir / "test" if test else ddir) / f"{digest_date}_digest.html"
    if not path.exists():
        raise EmailError(f"Digest not found: {path.relative_to(ROOT)}")
    page = path.read_text(encoding="utf-8")
    if "[[" in page:
        raise EmailError(f"{path.name} still has [[...]] link markers; run build_digest.py first")
    date_range = digest_date_range(page)
    if not date_range:
        raise EmailError(f"Could not find the date range under the title in {path.name}")
    s = email_settings(need_password=not dry_run)
    sender, to = _placeholders(s) if dry_run else (s["address"], s["to"])
    subject = f"{cfg['_subject_name']} weekly digest, {date_range}"
    msg = build_message(sender, to, subject, html_to_text(page), page)
    return _deliver(msg, s, dry_run, f"email_{market_id}_{digest_date}_digest.eml", "digest")


def log_tail(path: Path, n=10):
    """Last n lines of a log file, or a note saying why there are none."""
    if not path.exists():
        return [f"(log file not found: {path})"]
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return [f"(could not read the log: {exc})"]
    return lines[-n:] or ["(log file is empty)"]


def rerun_command(market_id: str):
    """What Michael types to rerun the digest by hand (PowerShell or Command Prompt)."""
    return [f'cd "{ROOT}"', f"py scripts/run_digest.py --market {market_id}"]


def send_alert(market_id: str, kind: str, error=None, retry_at=None, attempt=None,
               log_path=None, dry_run=False, test=False, delayed_from=None, extra_lines=None,
               details=None):
    """kind 'failed': this week's digest failed (market, time, error, full log path,
    the last 10 lines of the log and the command to rerun it by hand).
    kind 'waiting': the Claude usage limit was reached; the digest will be retried.
    kind 'token': the Claude token in .env ends soon or has ended (error says which).
    delayed_from: ISO time the alert was first written; it could not be sent then
    (e.g. offline) and is sent late by the catch-up, marked "DELAYED".
    extra_lines: lines added before the sign-off (e.g. what happened since).
    details: plain-text lines shown under the error (what Claude said, blocked
    commands, Claude Code warnings, what to do)."""
    setup_logging()
    if kind not in ALERT_KINDS:
        raise EmailError(f"Unknown alert kind {kind!r}; use one of {', '.join(ALERT_KINDS)}")
    try:
        name = load_market(market_id)["_market_name"]
    except EmailError:
        name = market_id  # still alert if the config itself is the problem
    now = datetime.now().strftime("%d %b %Y %H:%M")
    if delayed_from:
        try:
            first = datetime.fromisoformat(delayed_from).strftime("%d %b %Y %H:%M")
        except ValueError:
            first = delayed_from
        now = f"{first} (sent late on {now})"
    log_file = None
    if log_path:
        log_file = Path(log_path)
        if not log_file.is_absolute():
            log_file = ROOT / log_file
    if kind == "failed":
        subject = f"This week's digest failed: {name}"
        lines = ["This week's digest failed.", "",
                 f"Market: {name} ({market_id})",
                 f"Time: {now}",
                 f"Error: {error or 'not given'}"]
        lines += list(details or [])
        lines += [f"Log: {log_file or 'not given'}"]
        if log_file:
            lines += ["", "Last 10 lines of the log:"]
            lines += ["    " + ln for ln in log_tail(log_file)]
        lines += ["", "To rerun it by hand, open PowerShell or Command Prompt and type:"]
        lines += ["    " + ln for ln in rerun_command(market_id)]
    elif kind == "token":
        subject = "Market agent: renew the Claude token"
        lines = [f"The Claude token the market agent signs in with {error or 'ends soon'}.",
                 "The digest still runs for now.", "",
                 "To renew it:",
                 "1. In PowerShell, run:",
                 '    & "$env:USERPROFILE\\.local\\bin\\claude.exe" setup-token',
                 f"2. Open {ENV_PATH}",
                 "3. Replace the value of CLAUDE_CODE_OAUTH_TOKEN with the new token",
                 "4. Set CLAUDE_CODE_OAUTH_TOKEN_EXPIRES to one year from today (YYYY-MM-DD)", "",
                 "Never send the token by email or chat.", "",
                 f"Found by: {name} ({market_id})",
                 f"Time: {now}"]
    else:
        subject = f"Weekly digest waiting (usage limit): {name}"
        lines = ["The Claude usage limit was reached, so this week's digest is waiting.",
                 "Nothing to do, it will retry automatically.", "",
                 f"Market: {name} ({market_id})",
                 f"Time: {now}",
                 f"Next try: {retry_at or 'after the limit resets'}"]
        if attempt:
            lines.append(f"Retry: {attempt} of 2")
        if error:
            lines.append(f"Message: {error}")
        if log_file:
            lines.append(f"Log: {log_file}")
    if extra_lines:
        lines += [""] + list(extra_lines)
    lines += ["", "Sent automatically by run_digest.py"]
    if delayed_from:
        subject = "DELAYED - " + subject
        lines = ["DELAYED ALERT: this alert could not be sent when it was written (no internet",
                 "or an email problem). The daily catch-up is sending it now.", ""] + lines
    if test:  # a test of the alert email itself; nothing actually failed
        subject = "TEST - " + subject
        lines = ["TEST ALERT: this is a test of the alert email. Nothing has failed.", ""] + lines
    s = email_settings(need_password=not dry_run)
    sender, to = _placeholders(s) if dry_run else (s["address"], s["to"])
    msg = build_message(sender, to, subject, "\n".join(lines) + "\n")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return _deliver(msg, s, dry_run, f"email_{market_id}_{stamp}_alert-{kind}.eml", f"alert {kind}")


# ---------------------------------------------------------------- command line

def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Send the weekly digest or an alert by Gmail.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("digest", help="send markets/<id>/digests/<date>_digest.html")
    d.add_argument("--market", required=True)
    d.add_argument("--date", required=True, help="digest date YYYY-MM-DD")
    d.add_argument("--dry-run", action="store_true", help="save a .eml in logs/ instead of sending")
    a = sub.add_parser("alert", help="send a failure or waiting alert")
    a.add_argument("--market", required=True)
    a.add_argument("--kind", required=True, choices=ALERT_KINDS)
    a.add_argument("--error")
    a.add_argument("--retry-at")
    a.add_argument("--attempt", type=int)
    a.add_argument("--log-path")
    a.add_argument("--test", action="store_true", help='mark the alert as a test ("TEST" in the subject)')
    a.add_argument("--dry-run", action="store_true", help="save a .eml in logs/ instead of sending")
    args = ap.parse_args()

    try:
        if args.cmd == "digest":
            path = send_digest(args.market, args.date, dry_run=args.dry_run)
        else:
            path = send_alert(args.market, args.kind, error=args.error, retry_at=args.retry_at,
                              attempt=args.attempt, log_path=args.log_path, dry_run=args.dry_run,
                              test=args.test)
    except EmailError as exc:
        log.error("%s", str(exc).splitlines()[0])
        print(f"ERROR: {exc}")
        return exc.code
    if path:
        print(f"Dry run, nothing sent. Email saved to: {path}")
    else:
        print("Email sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
