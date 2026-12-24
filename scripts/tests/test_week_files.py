"""Offline test: the collector files each item in the week file of its own date
(Sunday to Saturday) and skips items already in those files. No network calls;
runs on a temporary copy of the market folder, never on the real news files.

Usage:  py scripts/tests/test_week_files.py
Exit code 0 if every check passes, 1 otherwise.
"""
import csv
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REAL_ROOT / "scripts"))
import collect_news as cn  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

MARKET = "israeli-credit"
tmp = Path(tempfile.mkdtemp(prefix="weekfiles_"))
(tmp / "markets" / MARKET / "news").mkdir(parents=True)
(tmp / "logs").mkdir()
shutil.copy(REAL_ROOT / "markets" / MARKET / "config.yaml", tmp / "markets" / MARKET / "config.yaml")
cn.ROOT = tmp

# "now" is Sunday 6 Dec 2026, 08:00: the digest run for the week 29 Nov to 5 Dec
FAKE_NOW = datetime(2026, 12, 6, 8, 0)


class FakeDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FAKE_NOW


cn.datetime = FakeDateTime


def item(day, title, link):
    return {"date": datetime(2026, 12, day[0], day[1]) if isinstance(day, tuple) else day,
            "source": "Globes", "title": title, "link": link, "language": "en",
            "keywords": {"credit"}, "origin": "rss"}


batch = [
    item(datetime(2026, 12, 5, 22, 30), "Saturday night story", "https://www.globes.co.il/a1"),
    item(datetime(2026, 12, 6, 7, 15), "Sunday morning story", "https://www.globes.co.il/a2"),
    item(datetime(2026, 12, 1, 10, 0), "Tuesday story", "https://www.globes.co.il/a3"),
    item(datetime(2026, 11, 28, 12, 0), "Older Saturday story", "https://www.globes.co.il/a4"),
]


class FakeFetcher:
    ok, failed = 5, 0


def run(rows):
    cn.Fetcher = lambda: FakeFetcher()
    cn.collect_rss = lambda *a, **k: list(rows)
    cn.collect_google_news = lambda *a, **k: []
    cn.netcheck.wait_for_internet = lambda *a, **k: True  # never touch the network
    sys.argv = ["collect_news.py", "--market", MARKET, "--no-catch-up"]
    return cn.main()


def titles(week):
    p = tmp / "markets" / MARKET / "news" / f"{week}_news.csv"
    if not p.exists():
        return None
    with open(p, encoding="utf-8-sig", newline="") as f:
        return sorted(r["title"] for r in csv.DictReader(f))


checks = []
code = run(batch)
checks.append(("first run exits 0", code == 0))
checks.append(("Saturday-night and Tuesday stories in week 2026-11-29",
               titles("2026-11-29") == ["Saturday night story", "Tuesday story"]))
checks.append(("Sunday-morning story in week 2026-12-06", titles("2026-12-06") == ["Sunday morning story"]))
checks.append(("28 Nov story in week 2026-11-22", titles("2026-11-22") == ["Older Saturday story"]))

# second run: same items again plus one new; nothing may be added twice
code = run(batch + [item(datetime(2026, 12, 4, 9, 0), "Friday story", "https://www.globes.co.il/a5")])
checks.append(("second run exits 0", code == 0))
checks.append(("no duplicates, Friday story added to 2026-11-29",
               titles("2026-11-29") == ["Friday story", "Saturday night story", "Tuesday story"]))
checks.append(("2026-12-06 unchanged", titles("2026-12-06") == ["Sunday morning story"]))

print("=== Week-file test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
shutil.rmtree(tmp, ignore_errors=True)
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
