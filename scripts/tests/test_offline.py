"""Offline test (simulated, dry run): what happens when the PC has no internet.

  A. run_digest.py offline all the time: checks every "30 minutes" (1 s here) 24 times
     (12 hours), fails, cannot send the alert, saves ALERT_NOT_SENT for the catch-up
  B. run_digest.py offline at first, then back: waits once, then completes
  C. catch-up, dry run: sends a built-but-unsent digest and the unsent alert as .eml,
     deletes and changes nothing
  D. catch-up, live (email mocked): digest marked sent, alert sent as DELAYED,
     ALERT_NOT_SENT file deleted only after it was sent; a failed send keeps the file
  E. catch-up while offline, or while a digest run is in progress: does nothing
  F. collector offline all the time: checks every "30 minutes" (1 s here) for
     "3 hours", exits 4 with an OFFLINE line, and the run note's collector line says so
  G. collector offline at first, then back: collects normally

Never touches the real logs, run state, news files or history; never sends email.
Usage:  py scripts/tests/test_offline.py      (about 40 seconds)
Exit code 0 if every check passes, 1 otherwise.
"""
import json
import shutil
import sys
import tempfile
from argparse import Namespace
from datetime import date, datetime
from pathlib import Path

from fixture_project import make_project  # noqa: E402

REAL_ROOT = make_project()  # temporary project with made-up data
sys.path.insert(0, str(REAL_ROOT / "scripts"))
import collect_news as cn  # noqa: E402
import history  # noqa: E402
import run_digest as rd  # noqa: E402
import send_email  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

M = "israeli-credit"
tmp = Path(tempfile.mkdtemp(prefix="offline_test_"))
logs = tmp / "logs"
logs.mkdir()
rd.LOG_DIR = logs
send_email.LOG_DIR = logs
rd.lock_path = lambda market: tmp / "run_digest.lock"
checks = []
# the week and digest date the simulations (A, B) use; the catch-up fixture below uses
# the same, whatever real digests exist
SIM_WEEK, SIM_DATE = rd.latest_digest(M)


def check(name, good):
    checks.append((name, bool(good)))


def run_args(sim):
    return Namespace(market=M, dry_run=True, week=None, simulate=sim, retry_wait_seconds=1)


def run_digest_main(sim):
    """Like run_digest.main(), with a fresh log file."""
    for h in list(rd.log.handlers):
        rd.log.removeHandler(h)
    log_path = rd.setup_logging(M)
    run = rd.Run(run_args(sim), log_path)
    try:
        return run.main(), log_path
    except rd.RunFailed as exc:
        rd.log.error("FAILED: %s", exc)
        return (1 if run.alert("failed", error=str(exc)) else 2), log_path


# ---- A. offline all the time
code, lp = run_digest_main("offline")
text = lp.read_text(encoding="utf-8")
notes = sorted(logs.glob(f"ALERT_NOT_SENT_{M}_*.txt"))
check("A run_digest offline: 24 waits logged (12 h at 30 min)", text.count("Offline (smtp.gmail.com:465") == 24)
check("A gives up with an OFFLINE line", "OFFLINE: no internet access" in text)
check("A exit 2 (alert could not be sent)", code == 2)
check("A ALERT_NOT_SENT file saved", len(notes) == 1)
data = rd.read_unsent_alert(notes[0]) if notes else {}
check("A file holds the alert (kind failed, offline error)",
      data.get("kind") == "failed" and "offline" in data.get("error", ""))

# ---- B. offline once, then back
code, lp = run_digest_main("offline-once")
text = lp.read_text(encoding="utf-8")
check("B offline once: one wait, then 'Internet is back'",
      text.count("Offline (smtp.gmail.com:465") == 1 and "Internet is back" in text)
check("B completes (digest saved as .eml, exit 0)", code == 0 and "run_digest done" in text)

# ---- catch-up setup: a temporary run state with one built-but-unsent live digest
state_file = tmp / "run_state.json"


class TmpState(rd.State):
    def __init__(self, market, enabled=True):
        self.path, self.enabled = state_file, True
        self.data = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}


rd.State = TmpState
week_entry = {SIM_WEEK: {"digest_date": SIM_DATE, "mode": "live",
                           "digest_path": f"markets/{M}/digests/{SIM_DATE}_digest.html",
                             "built_at": datetime.now().isoformat(timespec="seconds")}}
state_file.write_text(json.dumps(week_entry), encoding="utf-8")
online = lambda host, port, timeout=10: True    # noqa: E731
offline = lambda host, port, timeout=10: False  # noqa: E731

# ---- C. catch-up, dry run
for old in logs.glob("*.eml"):  # B saved a digest .eml with the same name
    old.unlink()
before = set()
done = rd.catch_up(M, dry_run=True, check=online)
new_eml = set(logs.glob("*.eml")) - before
check("C dry run: digest and alert saved as .eml",
      done["digests"] == [SIM_WEEK] and len(done["alerts"]) == 1 and len(new_eml) == 2)
check("C dry run: ALERT_NOT_SENT kept, state unchanged",
      notes[0].exists() and "sent_at" not in json.loads(state_file.read_text())[SIM_WEEK])
delayed = [p for p in new_eml if "alert" in p.name]
if delayed:
    import email
    from email import policy
    msg = email.message_from_bytes(delayed[0].read_bytes(), policy=policy.default)
    body = msg.get_body(("plain",)).get_content()
    check("C delayed alert: subject starts DELAYED, body says when it was written",
          msg["Subject"].startswith("DELAYED - This week's digest failed") and "sent late on" in body)
    print("\n--- C: the delayed alert as it would arrive ---")
    print("Subject:", msg["Subject"])
    print("\n".join(body.splitlines()[:9]))
    print("---\n")

# ---- E. offline, or a run in progress: nothing happens
done = rd.catch_up(M, check=offline)
check("E catch-up offline: skipped, file kept", done["skipped"] == "offline" and notes[0].exists())
(tmp / "run_digest.lock").write_text("123 test", encoding="utf-8")
done = rd.catch_up(M, check=online)
check("E catch-up during a digest run: skipped", done["skipped"] == "run in progress")
(tmp / "run_digest.lock").unlink()

# ---- D. catch-up, live, with email mocked
sent = []
real_digest, real_alert = send_email.send_digest, send_email.send_alert
send_email.send_alert = lambda *a, **k: (_ for _ in ()).throw(send_email.EmailError("SMTP down"))
send_email.send_digest = lambda market, d, dry_run=False, test=False: sent.append(("digest", d))
done = rd.catch_up(M, check=online)
check("D alert send fails: ALERT_NOT_SENT kept", notes[0].exists() and done["kept"])
state_file.write_text(json.dumps(week_entry), encoding="utf-8")  # reset: digest not sent yet
sent.clear()
send_email.send_alert = lambda market, kind, **k: sent.append(("alert", kind, k.get("delayed_from"),
                                                               k.get("extra_lines")))
done = rd.catch_up(M, check=online)
st = json.loads(state_file.read_text())[SIM_WEEK]
check("D live: digest sent once and marked sent by the catch-up",
      sent[0] == ("digest", SIM_DATE) and st.get("sent_by") == "catch-up" and st.get("sent_at"))
check("D live: alert sent as DELAYED, mentions the digest now sent",
      sent[1][0] == "alert" and sent[1][2] and "has been sent" in " ".join(sent[1][3]))
check("D live: ALERT_NOT_SENT deleted after sending", not notes[0].exists())
sent.clear()
done = rd.catch_up(M, check=online)
check("D second catch-up: nothing left to send", sent == [] and not done["digests"] and not done["alerts"])
send_email.send_digest, send_email.send_alert = real_digest, real_alert

# ---- F and G. collector offline
croot = tmp / "croot"
(croot / "markets" / M / "news").mkdir(parents=True)
(croot / "logs").mkdir()
shutil.copy(REAL_ROOT / "markets" / M / "config.yaml", croot / "markets" / M / "config.yaml")
cn.ROOT = croot
history.ROOT = croot


class FakeFetcher:
    ok, failed = 5, 0


cn.Fetcher = lambda: FakeFetcher()
cn.collect_rss = lambda *a, **k: [{"date": datetime.now(), "source": "Globes", "title": "Test story",
                                   "link": "https://www.globes.co.il/t1", "language": "en",
                                   "keywords": {"credit"}, "origin": "rss"}]
cn.collect_google_news = lambda *a, **k: []


def collector(mode):
    for h in list(cn.log.handlers):
        cn.log.removeHandler(h)
    sys.argv = ["collect_news.py", "--market", M, "--no-catch-up",
                "--simulate-offline", mode, "--offline-wait-seconds", "1"]
    code = cn.main()
    return code, sorted((croot / "logs").glob("collect_*.log"))[-1].read_text(encoding="utf-8")


code, text = collector("always")
check("F collector offline: 6 waits logged (3 h at 30 min)", text.count("Offline (news.google.com:443") == 6)
check("F collector exits 4 with an OFFLINE line", code == 4 and "nothing collected" in text)
line = history.collector_status(M, cn.week_start_date(date.today(), "sunday"), today=date.today())
print("F run note line:", line)
check("F run note reports the offline day", "offline, no internet for 3 hours" in line)
import time as _t
_t.sleep(1.1)  # next log file gets a new name
code, text = collector("once")
check("G collector offline once: one wait, then collects", code == 0 and
      text.count("Offline (news.google.com:443") == 1 and "Internet is back" in text and
      "=== collect_news done" in text)
line = history.collector_status(M, cn.week_start_date(date.today(), "sunday"), today=date.today())
check("G a later good run the same day clears the day", "offline" not in line)

shutil.rmtree(tmp, ignore_errors=True)
print("=== Offline test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
