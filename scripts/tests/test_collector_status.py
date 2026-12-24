"""Offline test of the run note's collector line (history.py collector-status):
failed days, days with no run, days with some failed fetches.
Uses made-up logs in a temporary folder; never reads or changes the real logs.

Usage:  py scripts/tests/test_collector_status.py
Exit code 0 if every check passes, 1 otherwise.
"""
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import history  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

tmp = Path(tempfile.mkdtemp(prefix="collstatus_"))
(tmp / "logs").mkdir()
history.ROOT = tmp
M = "israeli-credit"


def write_log(stamp, *lines):
    (tmp / "logs" / f"collect_{M}_{stamp}.log").write_text(
        "\n".join(["2026-11-29 21:00:00 INFO    === collect_news start: market=" + M, *lines]),
        encoding="utf-8")


OK = ("2026-11-29 21:02:00 INFO    Fetches ok=84 failed=0", "2026-11-29 21:02:00 INFO    === collect_news done")
write_log("20261129_210000", *OK)                                   # Sun ok
write_log("20261130_210000", "x ERROR   Every fetch failed; no file written",
          "x INFO    Fetches ok=0 failed=84")                       # Mon failed
# Tue: no log at all (PC off)
write_log("20261202_210000", "x INFO    Fetches ok=80 failed=4",
          "x INFO    === collect_news done")                        # Wed partial
write_log("20261203_210000", "x INFO    Window: ...")              # Thu crashed, then...
write_log("20261203_221500", *OK)                                   # ...rerun ok the same day
write_log("20261204_210000", "x INFO    Window: ...")              # Fri crashed, no rerun
write_log("20261205_210000", "x ERROR   Could not save CSV: disk full",
          "x INFO    Fetches ok=84 failed=0")                       # Sat save failed

line = history.collector_status(M, date(2026, 11, 29), today=date(2026, 12, 6))
print(line)
checks = [
    ("Mon failed: every fetch failed", "Mon 30 Nov (every fetch failed)" in line),
    ("Tue did not run", "did not run on Tue 1 Dec" in line),
    ("Wed some fetches failed", "Wed 2 Dec (4 of 84 fetches)" in line),
    ("Thu rerun ok, not reported", "Thu 3 Dec" not in line),
    ("Fri stopped before finishing", "Fri 4 Dec (stopped before finishing)" in line),
    ("Sat could not save", "Sat 5 Dec (could not save the news file)" in line),
    ("Sun ok, not reported", "Sun 29 Nov" not in line),
]
shutil.rmtree(tmp, ignore_errors=True)
(tmp / "logs").mkdir(parents=True)
for d in range(29, 31):
    write_log(f"202611{d}_210000", *OK)
for d in range(1, 6):
    write_log(f"202612{d:02d}_210000", *OK)
clean = history.collector_status(M, date(2026, 11, 29), today=date(2026, 12, 6))
print(clean)
checks.append(("all days ok", clean == "Collector: daily runs completed every day this week"))

# collector_task_since: days with no run before the task was created
shutil.rmtree(tmp, ignore_errors=True)
(tmp / "logs").mkdir(parents=True)
write_log("20261130_210000", *OK)                                   # Mon: a run by hand
args = (M, date(2026, 11, 29))
old = history.collector_status(*args, today=date(2026, 12, 6))
checks.append(("no collector_task_since: the old wording", "did not run on Sun 29 Nov, Tue 1 Dec, Wed 2 Dec"
               in old and "(PC off or task missed)" in old and "no scheduled task" not in old))
after = history.collector_status(*args, today=date(2026, 12, 6), task_since=date(2026, 12, 7))
print(after)
checks.append(("task created after the week: every missed day 'no scheduled task yet'",
               "(no scheduled task yet)" in after and "PC off" not in after and "Mon 30 Nov" not in after))
mid = history.collector_status(*args, today=date(2026, 12, 6), task_since=date(2026, 12, 2))
print(mid)
checks.append(("task from Wed: Sun and Tue no task yet; Wed to Sat missed",
               "did not run on Sun 29 Nov, Tue 1 Dec (no scheduled task yet)" in mid
               and "did not run on Wed 2 Dec, Thu 3 Dec, Fri 4 Dec, Sat 5 Dec (PC off or task missed)" in mid))
checks.append(("date as text (YAML) works the same",
               history.collector_status(*args, today=date(2026, 12, 6), task_since="2026-12-02") == mid))
rcfg, ccfg = history.load_config("israel-renewables"), history.load_config("israeli-credit")
real = history.collector_status("no-logs-market", date(2026, 11, 22), today=date(2026, 12, 1),
                                task_since=rcfg.get("collector_task_since"))
print(real)
checks.append(("configs: renewables 2026-12-01, credit 2026-11-24; week of 22 Nov says no task yet",
               str(rcfg.get("collector_task_since")) == "2026-12-01"
               and str(ccfg.get("collector_task_since")) == "2026-11-24"
               and real.endswith("Sat 28 Nov (no scheduled task yet)")))
shutil.rmtree(tmp, ignore_errors=True)

print("=== Collector-status test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
