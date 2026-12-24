"""Test the region title rule (config region_title_sources): titles from international
sources must name the region (en_query_suffix: Israel, Israeli, Israelis), in Google News
results and in those sources' feeds; other sources are not affected. No network.

Usage:  py scripts/tests/test_region_titles.py
Exit code 0 if every check passes, 1 otherwise.
"""
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import collect_news as cn  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

checks = []


def check(name, good):
    checks.append((name, bool(good)))


now = datetime.now()
st = time.gmtime(time.time() - 3600)


def entry(title, host, link):
    return {"title": title, "link": link, "published_parsed": st,
            "source": {"href": f"https://{host}", "title": ""}}


class Feed:
    def __init__(self, entries):
        self.entries = entries


class Fetcher:
    ok = failed = 0

    def __init__(self, entries):
        self.e = entries

    def get_feed(self, url, label):
        return Feed(self.e)


cfg = {"keywords": {"storage": {"en": ["battery storage"]}},
       "source_domains": {"Renewables Now": ["renewablesnow.com"], "Globes": ["globes.co.il"]},
       "en_query_suffix": "Israel", "en_title_filter": True, "exclude_phrases": [],
       "region_title_sources": ["Renewables Now"], "gn_pause_seconds": 0}
entries = [entry("HEXA receives loans for battery storage projects in Japan", "renewablesnow.com", "https://renewablesnow.com/a"),
           entry("Israeli developer wins battery storage tender", "renewablesnow.com", "https://renewablesnow.com/b"),
           entry("Nofar adds battery storage to Negev farm", "globes.co.il", "https://globes.co.il/c")]
cn.time.sleep = lambda s: None
rows = cn.collect_google_news(cfg, Fetcher(entries), now - timedelta(days=7), 7, {}, {}, [])
titles = {r["title"] for r in rows}
check("Google News: international source title without Israel dropped",
      "HEXA receives loans for battery storage projects in Japan" not in titles)
check("Google News: international source title with 'Israeli' kept",
      "Israeli developer wins battery storage tender" in titles)
check("Google News: other sources not affected (Globes title without Israel kept)",
      "Nofar adds battery storage to Negev farm" in titles)

feed_cfg = dict(cfg, rss_feeds=[{"source": "Renewables Now", "name": "RN", "url": "x", "keep": "keyword"},
                                {"source": "Globes", "name": "G", "url": "y", "keep": "keyword"}])
matcher = cn.KeywordMatcher(cfg["keywords"], [], None)


class FeedFetcher(Fetcher):
    def get_feed(self, url, label):
        return Feed([entries[0], entries[1]] if url == "x" else [entries[2]])


rows = cn.collect_rss(feed_cfg, FeedFetcher(entries), matcher, now - timedelta(days=7), {})
titles = {r["title"] for r in rows}
check("Feeds: the same rule for the source's own feed",
      "HEXA receives loans for battery storage projects in Japan" not in titles
      and "Israeli developer wins battery storage tender" in titles
      and "Nofar adds battery storage to Negev farm" in titles)
names, rx = cn.region_title_rule({"region_title_sources": ["X"], "en_query_suffix": "Israel"})
check("Region words: Israel, Israeli, Israelis, Israel's; not Disraeli",
      all(rx.search(t) for t in ("Israel grid", "Israeli firm", "Israelis buy", "Israel’s plan"))
      and not rx.search("Disraeli Gears"))
check("No rule without region_title_sources (credit market unchanged)",
      cn.region_title_rule({"en_query_suffix": "Israel"}) == (set(), None))
try:
    bad = dict(cfg, region_title_sources=["Not A Source"])
    import json, tempfile, shutil  # noqa: E401
    tmp = Path(tempfile.mkdtemp())
    (tmp / "markets" / "m").mkdir(parents=True)
    (tmp / "markets" / "m" / "config.yaml").write_text(json.dumps(bad), encoding="utf-8")
    old = cn.ROOT
    cn.ROOT = tmp
    try:
        cn.load_config("m")
        refused = False
    except ValueError as exc:
        refused = "region_title_sources" in str(exc)
    finally:
        cn.ROOT = old
        shutil.rmtree(tmp, ignore_errors=True)
except Exception:
    refused = False
check("Config check: a name that is not a source is refused", refused)

print("=== Region-title test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
