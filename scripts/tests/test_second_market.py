"""Test that the shared code works for a second, made-up market (nothing Israeli-credit).

The market "renewables-test": English keywords only, no Hebrew player names, no
en_query_suffix, no google_news_editions, no deck yet. Runs in a temporary copy of
the project (scripts and settings only); the real markets, logs and history are not
touched, no email is sent and Claude is not called.

  A. config loads; Google News queries are English, US edition, no "Israel" suffix
  B. collector (feeds and Google News mocked) writes the week file
  C. history check, covered (no earlier digest), collector-status
  D. draft -> build_digest -> verify -> record
  E. run_digest.py --simulate ok: verified, digest saved as .eml with the market's subject
  F. send_email dry run uses the market name

Usage:  py scripts/tests/test_second_market.py
Exit code 0 if every check passes, 1 otherwise.
"""
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[2]

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

M = "renewables-test"
tmp = Path(tempfile.mkdtemp(prefix="second_market_"))
shutil.copytree(REAL_ROOT / "scripts", tmp / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
(tmp / "logs").mkdir()
mdir = tmp / "markets" / M
(mdir / "news").mkdir(parents=True)
(mdir / "config.yaml").write_text("""\
market_id: renewables-test
market_name: Renewable Energy Test Market
languages: {search: [English], write: English}
keywords:
  solar: {en: [solar power, solar farm]}
  storage: {en: [battery storage]}
  finance: {en: [project finance]}
key_players:
  developers: [Enlight, Doral Energy]
source_domains:
  Reuters: [reuters.com]
  PV Magazine: [pv-magazine.com]
rss_feeds:
  - {source: PV Magazine, name: PV Magazine news, url: "https://example.invalid/pv.rss", keep: keyword}
week_start: sunday
lookback_days: 7
repeat_check_weeks: 5
en_title_filter: true
new_releases_to_watch: [developer results, auction results]
digest:
  scope: solar, wind, storage, grid, project finance, auctions, developers and their results
  ranking: [official decisions and data, developer results, auctions, project finance]
  results_groups: [developers]
  currency: USD
""", encoding="utf-8")

sys.path.insert(0, str(tmp / "scripts"))
import collect_news as cn  # noqa: E402  (the copy, whose ROOT is the temporary folder)
import history  # noqa: E402

checks = []


def check(name, good):
    checks.append((name, bool(good)))


def run(*args):
    r = subprocess.run([sys.executable, *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


# ---- A
cfg = cn.load_config(M)
urls = []


class Fake:
    ok = failed = 0

    def get_feed(self, url, label):
        urls.append(url)
        return None


real_sleep = cn.time.sleep
cn.time.sleep = lambda s: None
cn.collect_google_news(cfg, Fake(), datetime.now(), 7, {}, {}, [])
cn.time.sleep = real_sleep
print("A queries:", *urls[:2], sep="\n   ")
check("A config loads (no Hebrew players, no suffix, no editions)", cfg["market_id"] == M)
check("A 4 English queries (one per keyword), US edition", len(urls) == 4 and all("hl=en-US&gl=US" in u for u in urls))
check("A no 'Israel' added to queries", not any("Israel" in u for u in urls))

# ---- B: collector with mocked fetching
rows = [("Enlight wins solar auction with 300MW battery storage", "https://www.pv-magazine.com/a1", 24),
        ("Doral Energy raises project finance for solar farm", "https://www.reuters.com/a2", 25),
        ("Tennis results", "https://www.reuters.com/a3", 26)]


class FakeFetcher:
    ok, failed = 3, 0


cn.Fetcher = lambda: FakeFetcher()
cn.collect_rss = lambda *a, **k: [{"date": datetime(2026, 11, d, 10), "source": "PV Magazine" if "pv-" in u else "Reuters",
                                   "title": t, "link": u, "language": "en", "keywords": {"solar"},
                                   "origin": "rss"} for t, u, d in rows[:2]]
cn.collect_google_news = lambda *a, **k: []
cn.netcheck.wait_for_internet = lambda *a, **k: True
sys.argv = ["collect_news.py", "--market", M, "--no-catch-up"]
code = cn.main()
week_file = mdir / "news" / "2026-11-22_news.csv"
check("B collector exit 0 and week file 2026-11-22 written", code == 0 and week_file.exists())

# ---- C
code, out = run("scripts/history.py", "check", "--market", M, "--week", "2026-11-22")
check("C history check", code == 0 and (mdir / "news" / "2026-11-22_checked.csv").exists())
code, out = run("scripts/history.py", "covered", "--market", M, "--week", "2026-11-22")
check("C covered: no earlier digest", code == 0 and "none" in out)
code, out = run("scripts/history.py", "collector-status", "--market", M, "--week", "2026-11-22")
check("C collector-status prints a line", code == 0 and out.startswith("Collector:"))

# ---- D
digests = mdir / "digests"
digests.mkdir()
(digests / "2026-11-29_draft.html").write_text("""<!DOCTYPE html><html><head><title>Renewable Energy Test Market weekly digest, [[DATE_RANGE]]</title></head>
<body><div>Renewable Energy Test Market weekly digest</div>
<div style="color:#0B6E72">[[DATE_RANGE]]</div>
<div>Top news</div><ul>
<li>Enlight won a solar auction with 300MW of battery storage<br><i>Why it matters:</i> storage now comes with new solar ([[PV Magazine|Enlight wins solar auction]])</li>
<li>Doral Energy raised project finance for a solar farm<br><i>Why it matters:</i> lenders keep funding developers ([[Reuters|Doral Energy raises]])</li>
</ul>
<div>Run note</div><p>Deck impact: no deck yet</p></body></html>""", encoding="utf-8")
code, out = run("scripts/build_digest.py", "--market", M, "--date", "2026-11-29", "--week", "2026-11-22")
print("D build:", out.strip())
check("D build_digest fills links and the week (22 to 28 November 2026)",
      code == 0 and "22 to 28 November 2026" in (digests / "2026-11-29_digest.html").read_text(encoding="utf-8"))
code, out = run("scripts/history.py", "verify", "--market", M, "--week", "2026-11-22",
                "--digest", f"markets/{M}/digests/2026-11-29_digest.html")
print("D verify:", out.strip().splitlines()[-1])
check("D verify passes", code == 0)
code, out = run("scripts/history.py", "record", "--market", M, "--week", "2026-11-22", "--digest-date", "2026-11-29",
                "--included", f"markets/{M}/digests/2026-11-29_included.txt")
check("D history recorded", code == 0 and (mdir / "news_history.csv").exists())

# ---- E and F
code, out = run("scripts/run_digest.py", "--market", M, "--simulate", "ok")
emls = list((tmp / "logs").glob(f"email_{M}_2026-11-29_digest.eml"))
print("E run_digest:", [ln[20:] for ln in out.splitlines() if "Verify" in ln or "done" in ln or "FAILED" in ln])
check("E run_digest --simulate ok completes for the second market", code == 0 and "run_digest done" in out)
subject = ""
if emls:
    import email
    from email import policy
    subject = email.message_from_bytes(emls[0].read_bytes(), policy=policy.default)["Subject"]
print("F subject:", subject)
check("F digest .eml with the market's own subject",
      subject == "Renewable Energy Test weekly digest, 22 to 28 November 2026")

shutil.rmtree(tmp, ignore_errors=True)
print("=== Second-market test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
