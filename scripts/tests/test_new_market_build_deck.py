"""End-to-end test of /new-market and /build-deck's scripts on a made-up market.

No web, no real market, no Claude: a temporary copy of the project (scripts + settings),
canned answers for every approval step, a small canned fact base, and a local feed
server on 127.0.0.1 for the feed test. Every step runs the real command-line scripts.

  /new-market (list by list): start, lists proposed and approved one at a time
  (out-of-order and early save refused), an edited approval, feed test, save, the market
  already set up refused, collector summary, settings lines (apply), staggered task times
  /new-market (one run): a partial draft kept without config.yaml; the full draft writes
  config.yaml with setup_status: draft; start resumes it; tasks, settings --apply and
  build_deck init refuse a draft; config checker rounds recorded (wrong path refused, 4th
  round refused); report quotes the Summary lines; finalize; a final config not
  overwritten by draft
  /build-deck: init, fact checks (unopened fact, unapproved domain refused), a slide with
  an untraced number refused, 3 chapters built, each checked by canned checker findings
  and closed (one with a must-fix round 1 and a clean round 2), a simulated stop and
  resume between chapters 1 and 2 (fresh process, build_state.json read from disk),
  storyline, assemble v1 (draft), check_deck 0 errors, previews, whole-deck round,
  deck-done, deck-key-facts proposal, report, publish

Usage:  py scripts/tests/test_new_market_build_deck.py [--keep]
        --keep leaves the previews in the scratch folder printed at the end
Exit code 0 if every check passes, 1 otherwise.
"""
import http.server
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[2]
KEEP = "--keep" in sys.argv

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

tmp = Path(tempfile.mkdtemp(prefix="newmarket_"))
shutil.copytree(REAL_ROOT / "scripts", tmp / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
(tmp / ".claude").mkdir()
shutil.copy(REAL_ROOT / ".claude" / "settings.json", tmp / ".claude" / "settings.json")
(tmp / "logs").mkdir()
M = "solar-test"
setup = tmp / "markets" / M / "setup"
checks = []


def check(name, good):
    checks.append((name, bool(good)))


def run(*args):
    r = subprocess.run([sys.executable, *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def nm(*args):
    return run("scripts/new_market.py", *args)


def bd(*args):
    return run("scripts/deck/build_deck.py", *args)


def write(rel, obj):
    p = tmp / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1) if not isinstance(obj, str) else obj,
                 encoding="utf-8")
    return str(p)


# ================================================================ /new-market
code, out = nm("start", "--market", M, "--name", "Solar Test Market")
check("NM start creates the draft", code == 0 and (setup / "draft.json").exists())

LISTS = {
    "sources": {"official": ["Test Statistics Office", "Test Energy Ministry"],
                "company_filings": ["Company investor relations pages"],
                "international_bodies": ["International Energy Body"],
                "english_press": ["Test Energy Daily"], "hebrew_press": ["Test Hebrew Daily"]},
    "deck_sources": [{"name": "Test Statistics Office", "domain": "stats.example", "use": "capacity and generation"},
                     {"name": "International Energy Body", "domain": "ieb.example", "use": "peer comparison"},
                     {"name": "Sunco investor relations", "domain": "sunco.example", "use": "company results"}],
    "keywords": {"solar": {"he": ["אנרגיה סולארית"], "en": ["solar power", "solar farm"]},
                 "storage": {"en": ["battery storage"]}},
    "key_players": {"developers": ["Sunco", "Brightfield", "Gridline"]},
    "key_players_he": {"Sunco": {"search": "סאנקו", "match": ["סאנקו"]}},
    "metrics": {"capacity": "Installed solar capacity (GW)",
                "comparison": "Solar share of electricity vs peers"},
    "new_releases_to_watch": ["Statistics Office monthly generation", "Developer results"],
    "digest": {"scope": "solar generation, storage, grid, developers and their results, auctions, project finance",
               "ranking": ["official decisions and data", "developer results", "auctions", "project finance"],
               "results_groups": ["developers"], "currency": "USD"},
    "region": {"market_region": "Testland", "company_origin": "Any player active in Testland",
               "languages": {"search": ["Hebrew", "English"], "write": "English"},
               "en_query_suffix": "Testland", "week_start": "sunday"},
    "exclude_phrases": ["solar eclipse"],
}
c1, out1 = nm("propose", "--market", M, "--list", "keywords", "--file", write("markets/solar-test/setup/keywords.yaml",
                                                                                json.dumps(LISTS["keywords"])))
check("NM a list proposed before earlier ones are approved is refused", c1 == 1 and "approve these first" in out1)
c2, out2 = nm("save", "--market", M)
check("NM save before every list is approved is refused", c2 == 1 and "not all lists" in out2)
order_ok = True
for name in ["sources", "deck_sources", "keywords", "key_players", "key_players_he", "metrics",
             "new_releases_to_watch", "digest", "region", "exclude_phrases"]:
    f = write(f"markets/solar-test/setup/{name}.yaml", json.dumps(LISTS[name], ensure_ascii=False))
    c, o = nm("propose", "--market", M, "--list", name, "--file", f)
    if c != 0:
        order_ok = False
        print("propose failed:", name, o)
    if name == "metrics":  # Michael edits this one: an edited approval
        edited = dict(LISTS["metrics"], storage="Battery storage capacity (GWh)")
        c, o = nm("approve", "--market", M, "--list", name, "--file",
                  write("markets/solar-test/setup/metrics_edited.yaml", json.dumps(edited)))
    else:
        c, o = nm("approve", "--market", M, "--list", name)
    order_ok = order_ok and c == 0
check("NM ten lists proposed and approved one at a time (one edited)", order_ok)
c, o = nm("status", "--market", M)
check("NM status: next is the feeds", c == 0 and json.loads(o)["next"] == "feeds")

# feed test against a local server (no web)
now = format_datetime(datetime.now(timezone.utc))
RSS = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>Test feed</title>
<item><title>Sunco opens new solar power plant</title><link>https://testenergy.example/a1</link><pubDate>{now}</pubDate></item>
<item><title>Football results</title><link>https://testenergy.example/a2</link><pubDate>{now}</pubDate></item>
</channel></rss>"""


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = RSS.encode() if self.path == "/feed.xml" else b"not found"
        self.send_response(200 if self.path == "/feed.xml" else 404)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
feeds = [{"source": "Test Energy Daily", "name": "Test Energy Daily news", "url": f"http://127.0.0.1:{port}/feed.xml"},
         {"source": "Test Energy Daily", "name": "Broken feed", "url": f"http://127.0.0.1:{port}/missing.xml"}]
c, o = nm("test-feeds", "--market", M, "--file", write("markets/solar-test/setup/feeds_test.yaml", json.dumps(feeds)))
res = [json.loads(line) for line in o.splitlines() if line.startswith("{")]
srv.shutdown()
print("feed test:", [(r["name"], r["status"], r.get("recent"), r.get("kept")) for r in res])
check("NM feed test: working feed 2 recent items, 1 kept by the keywords; broken feed 404",
      res and res[0]["status"] == 200 and res[0]["recent"] == 2 and res[0]["kept"] == 1 and res[1]["status"] == 404)
FEEDS = {"source_domains": {"Test Energy Daily": ["testenergy.example"], "Test Hebrew Daily": ["hebrewdaily.example"],
                            "Test Statistics Office": ["stats.example"]},
         "rss_feeds": [{"source": "Test Energy Daily", "name": "Test Energy Daily news",
                        "url": "https://testenergy.example/feed.xml", "keep": "keyword"}]}
nm("propose", "--market", M, "--list", "feeds", "--file", write("markets/solar-test/setup/feeds.yaml", json.dumps(FEEDS)))
nm("approve", "--market", M, "--list", "feeds")
c, o = nm("save", "--market", M)
cfg_path = tmp / "markets" / M / "config.yaml"
check("NM save writes config.yaml and the market folders",
      c == 0 and cfg_path.exists() and (tmp / "markets" / M / "deck" / "archive").exists())
sys.path.insert(0, str(tmp / "scripts"))
import yaml  # noqa: E402
cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
check("NM config has every approved list, the edit, defaults and Hebrew names",
      cfg["metrics"].get("storage") and cfg["key_players_he"]["Sunco"]["match"] == ["סאנקו"]
      and cfg["digest"]["currency"] == "USD" and cfg["lookback_days"] == 7 and cfg["deck_sources"])
c, o = nm("start", "--market", M, "--name", "Solar Test Market")
check("NM start on a market that is set up is refused", c == 1 and "already exists" in o)
(tmp / "logs" / f"collect_{M}_20270110_210000.log").write_text(
    "x INFO    Fetches ok=9 failed=0\n"
    "x INFO    Source Test Energy Daily                     kept_this_run= 12 new= 12\n"
    "x INFO    Source Test Hebrew Daily                     kept_this_run=  0 new=  0\n"
    "x INFO    Sources with zero results: Test Hebrew Daily\n"
    "x INFO    Top domains dropped (not in config): www.solarnews.example(14), www.other.example(3)\n",
    encoding="utf-8")
c, o = nm("summary", "--market", M)
sm = json.loads(o) if c == 0 else {}
check("NM collector summary: per source, zero results, dropped domains",
      sm.get("per_source", [{}])[0].get("kept") == 12 and "Test Hebrew Daily" in sm.get("zero", "")
      and "solarnews" in sm.get("dropped", ""))
c, o = nm("settings", "--market", M)
c2, o2 = nm("settings", "--market", M, "--apply")
st = json.loads((tmp / ".claude" / "settings.json").read_text(encoding="utf-8"))
check("NM settings: WebFetch lines for source and deck-source domains, applied",
      "WebFetch(domain:stats.example)" in o and "WebFetch(domain:www.sunco.example)" in o
      and "WebFetch(domain:ieb.example)" in st["permissions"]["allow"])
sys.path.insert(0, str(tmp / "scripts"))
import new_market  # noqa: E402
t = new_market.task_commands(M, taken=["israeli-credit"])
check("NM tasks staggered after israeli-credit: collector 21:15, digest Sunday 09:30",
      t["collector_time"] == "21:15" and t["digest_time"] == "Sunday 09:30" and "pyw.exe" in t["powershell"])

# ================================================================ /new-market in one run (draft)
D = "solar-draft"
dset = tmp / "markets" / D / "setup"


def findings_file(folder, name, market, mode, rnd, must, should=0, michael=0, chapter=None):
    head = f"# Checker findings: {mode} {market}{' ' + chapter if chapter else ''} round {rnd}"
    text = (f"{head}\nReviewed: test  |  Pages opened: 0 (0 matched, 0 mismatched, 0 unreachable)\n\nNo findings\n\n"
            f"Earlier findings: none\nSummary: {must} must fix, {should} should fix, {michael} for Michael to decide\n")
    return write(f"{folder}/{name}.r{rnd}.md", text)


nm("start", "--market", D, "--name", "Solar Draft Market")
partial = {k_: v for k_, v in LISTS.items()}
c, o = nm("draft", "--market", D, "--file", write(f"markets/{D}/setup/config_draft.yaml",
                                                  json.dumps(partial, ensure_ascii=False)))
check("NM1 a partial draft (no feeds yet) keeps the lists, writes no config.yaml",
      c == 1 and "Missing: ['feeds']" in o and not (tmp / "markets" / D / "config.yaml").exists())
FEEDS_D = {"source_domains": dict(FEEDS["source_domains"], **{"Test Energy Daily": ["draftnews.example"]}),
           "rss_feeds": [dict(FEEDS["rss_feeds"][0], url="https://draftnews.example/feed.xml")]}
full = dict(partial, feeds=FEEDS_D)
c, o = nm("draft", "--market", D, "--file", write(f"markets/{D}/setup/config_draft.yaml",
                                                  json.dumps(full, ensure_ascii=False)))
dcfg = tmp / "markets" / D / "config.yaml"
dtext = dcfg.read_text(encoding="utf-8") if dcfg.exists() else ""
check("NM1 the full draft writes config.yaml with setup_status: draft",
      c == 0 and "\nsetup_status: draft\n" in dtext and yaml.safe_load(dtext)["setup_status"] == "draft")
c, o = nm("start", "--market", D, "--name", "Solar Draft Market")
check("NM1 start resumes a draft (not 'already exists')", c == 0 and "already exists" not in o)
c, o = nm("tasks", "--market", D)
check("NM1 tasks refused on a draft", c == 1 and "draft" in o and "Register-ScheduledTask" not in o)
before_settings = (tmp / ".claude" / "settings.json").read_text(encoding="utf-8")
c, o = nm("settings", "--market", D, "--news-only", "--apply")
check("NM1 settings --apply refused on a draft, settings.json unchanged",
      c == 1 and (tmp / ".claude" / "settings.json").read_text(encoding="utf-8") == before_settings)
c, o = bd("init", "--market", D, "--title", "x", "--date", "January 2027")
check("NM1 build_deck init refused on a draft config", c == 1 and "draft" in o)
c, o = nm("check-round", "--market", D, "--kind", "config", "--findings", write(f"markets/{D}/setup/other.md", "x"))
check("NM1 check-round with the findings file at the wrong path refused", c == 1 and "config.r1.md" in o)
for rnd, must in ((1, 2), (2, 1), (3, 0)):
    c, o = nm("check-round", "--market", D, "--kind", "config", "--findings",
              findings_file(f"markets/{D}/setup/checks", "config", D, "config", rnd, must, 1))
check("NM1 three config rounds recorded", c == 0 and "Summary: 0 must fix, 1 should fix" in o)
c, o = nm("check-round", "--market", D, "--kind", "config", "--findings",
          findings_file(f"markets/{D}/setup/checks", "config", D, "config", 4, 0))
check("NM1 a 4th config round refused", c == 1 and "3 rounds used" in o)
c, o = nm("check-round", "--market", D, "--kind", "digest", "--findings",
          findings_file(f"markets/{D}/setup/checks", "digest", D, "test-digest", 1, 0, 2, 1))
write(f"markets/{D}/setup/scope.yaml", "region: Testland\nprojects_abroad: out\n")
write(f"markets/{D}/setup/assumptions.md", "- Gridline counted as a developer (narrower reading)\n")
c, o = nm("report", "--market", D)
check("NM1 report: draft status, the Summary line of every round quoted, scope, assumptions, settings lines",
      c == 0 and "DRAFT" in o and o.count('"Summary: ') == 4
      and '"Summary: 0 must fix, 2 should fix, 1 for Michael to decide"' in o and "projects_abroad: out" in o
      and "Gridline counted" in o and '"WebFetch(domain:draftnews.example)",' in o)
c, o = nm("finalize", "--market", D)
ftext = dcfg.read_text(encoding="utf-8")
dj = json.loads((dset / "draft.json").read_text(encoding="utf-8"))
check("NM1 finalize: setup_status gone, every list approved, content kept",
      c == 0 and "setup_status" not in ftext and "approved by Michael in one report" in ftext
      and yaml.safe_load(ftext)["digest"]["currency"] == "USD"
      and all(v["status"] == "approved" for k_, v in dj["lists"].items() if k_ in new_market.needed(dj)))
c, o = nm("draft", "--market", D, "--file", str(dset / "config_draft.yaml"))
check("NM1 draft after finalize refused (a final config is never overwritten)", c == 1 and "is final" in o)
t = new_market.task_commands(D, taken=["israeli-credit"])
check("NM1 tasks work once the config is final", "Register-ScheduledTask" in t["powershell"])

# ================================================================ /build-deck
c, o = bd("init", "--market", M, "--title", "The Testland solar market", "--date", "January 2027",
          "--chapters", "definition,size,players")
check("BD init: plan with 3 chapters", c == 0 and "definition" in o)
# the canned facts below have no saved copies (test_sources.py covers those): an older-style build
_pp = tmp / "markets" / M / "deck" / "work" / "plan.json"
_plan = json.loads(_pp.read_text(encoding="utf-8"))
_plan.pop("sources_required", None)
_pp.write_text(json.dumps(_plan, indent=1), encoding="utf-8")
U = "https://stats.example/solar/2026"


def fact(i, claim, value, src="Test Statistics Office", url=U, tier="official", rel="high", **kw):
    return {"id": i, "claim": claim, "value": value, "unit": kw.pop("unit", ""), "as_of": kw.pop("as_of", "2025"),
            "source": src, "url": url, "opened": True, "opened_on": "2027-01-08", "tier": tier,
            "reliability": rel, **kw}


FACTS = {
    "definition": {"facts": [fact("scope", "Utility and rooftop solar above 1 MW connected to the Testland grid",
                                  "definition")], "gaps": []},
    "size": {"facts": [
        fact("cap_hist", "Installed solar capacity, end of year 2021-2025", [4.1, 5.0, 6.2, 7.4, 8.9], unit="GW"),
        fact("cap_h1_2026", "Installed capacity at end June 2026", 9.6, unit="GW", as_of="Jun 2026"),
        {"id": "cap_est", "claim": "Capacity end 2026 and 2027 (Est.)", "value": [10.3, 12.0], "estimate": True,
         "method": "H1 2026 actual plus H2 at the H1 pace; 2027 +16% (2021-25 average add, Statistics Office)",
         "confidence": "medium", "based_on": ["cap_hist", "cap_h1_2026"]},
        fact("share_peers", "Solar share of electricity 2025: Testland, Peer A, Peer B, OECD average",
             [14.0, 22.5, 18.3, 16.1], src="International Energy Body", url="https://ieb.example/share",
             tier="international", unit="%"),
        fact("storage", "Battery storage capacity end 2025", 1.8, unit="GWh"),
        fact("auctions", "Capacity awarded in 2025 auctions", 2.4, unit="GW", src="Test Energy Daily",
             url="https://testenergy.example/auctions-2025", tier="press", rel="medium", weak_flags=["single source"])],
        "gaps": [{"item": "Rooftop share of capacity", "why": "not disclosed by the Statistics Office"}]},
    "players": {"facts": [
        fact("sunco", "Sunco capacity 2025", 2.7, unit="GW", src="Sunco investor relations",
             url="https://sunco.example/ir/2025", tier="company"),
        fact("bright", "Brightfield capacity 2025", 1.6, unit="GW", src="Sunco investor relations",
             url="https://sunco.example/ir/peers", tier="company", rel="medium", weak_flags=["company's own claim"]),
        fact("grid", "Gridline capacity 2025", 0.9, unit="GW"),
        fact("total", "Total capacity 2025", 8.9, unit="GW"),
        fact("other", "Other developers' capacity 2025", 3.7, unit="GW"),
        fact("ratings", "Strength by segment: analyst judgement from capacity and project lists", "ratings",
             rel="low")], "gaps": []},
}
SLIDES = {
    "definition": {"watch_for": ["changes to the grid-connection threshold"], "slides": [
        {"type": "text_columns", "title": "We size the market as grid-connected solar above 1 MW, because that is where official data and money flow",
         "columns": [{"heading": "Definition", "bullets": ["Utility-scale and large rooftop solar", "Connected to the Testland grid"]},
                     {"heading": "Included", "bullets": ["Solar farms", "Rooftop systems above 1 MW", "Co-located storage"]},
                     {"heading": "Excluded", "bullets": ["Off-grid systems", "Solar water heating"]}],
         "so_what": ["The definition matches the Statistics Office series", "Storage is tracked with solar, not apart"],
         "sources": "Sources: Test Statistics Office (Jan 2027)", "notes": "Definition: https://stats.example/solar/2026",
         "facts": ["scope"]}]},
    "size": {"watch_for": ["Statistics Office monthly capacity", "new auction results"], "slides": [
        {"type": "column_chart", "title": "Solar capacity more than doubled to 8.9 GW in 2025, growing 21.4% a year since 2021",
         "chart_title": ["Installed solar capacity, end of year", "GW"],
         "legend_note": "2026 bar: actual to Jun-26 (9.6) + Est. Jul-Dec",
         "bars": [{"label": "2021", "value": 4.1, "kind": "actual"}, {"label": "2022", "value": 5.0, "kind": "actual"},
                  {"label": "2023", "value": 6.2, "kind": "actual"}, {"label": "2024", "value": 7.4, "kind": "actual"},
                  {"label": "2025", "value": 8.9, "kind": "actual"},
                  {"label": "2026", "value": 10.3, "kind": "split", "actual": 9.6},
                  {"label": "2027E", "value": 12.0, "kind": "estimate"}],
         "number_format": "0.0",
         "cagr": [{"from": 0, "to": 4, "text": "CAGR 2021-25: +21.4% →"},
                  {"from": 5, "to": 6, "text": "+16.5% Est. →", "kind": "estimate"}],
         "footnote": "Est. 2026: H1 actual plus H2 at the H1 pace; 2027: +16.5% (the 2021-25 average add)",
         "so_what": ["Growth is fast and steady: capacity added every year", "Expect about 12 GW by 2027 (Est.)"],
         "sources": "Sources: Test Statistics Office (Jan 2027). 2026-27 = Est.",
         "notes": "cap_hist, cap_h1_2026: https://stats.example/solar/2026. CAGR = (8.9/4.1)^(1/4) - 1 = 21.4%. "
                  "Est.: see appendix.", "facts": ["cap_hist", "cap_h1_2026", "cap_est"],
         "derived": [{"value": 21.4, "from": ["cap_hist"], "method": "CAGR 2021-25"},
                     {"value": 16.5, "from": ["cap_est"], "method": "growth 2026-27 Est."}]},
        {"type": "bar_chart", "title": "Testland gets 14% of its power from solar, behind both peers and below the OECD average of 16.1%",
         "chart_title": ["Solar share of electricity, 2025", "% of generation"],
         "categories": ["Testland", "Peer A", "Peer B", "OECD average"], "series": [{"name": "2025", "values": [14.0, 22.5, 18.3, 16.1]}],
         "number_format": "0.0", "highlight": "Testland",
         "so_what": ["Room to grow before the grid becomes the limit", "Peers show 18% to 23% is reachable"],
         "sources": "Sources: International Energy Body (Dec 2026)", "notes": "share_peers: https://ieb.example/share",
         "facts": ["share_peers"]},
        {"type": "cards", "title": "Storage and auctions are the next leg: 1.8 GWh of batteries and 2.4 GW awarded in 2025",
         "items": [{"title": "Battery storage", "big": "1.8 GWh", "text": "End 2025, Statistics Office"},
                   {"title": "Auction awards", "big": "2.4 GW", "text": "Awarded in 2025 (single source)"},
                   {"title": "Capacity", "big": "8.9 GW", "text": "End 2025"}], "cols": 3,
         "so_what": ["Storage turns cheap daytime power into evening supply"],
         "sources": "Sources: Test Statistics Office (Jan 2027); Test Energy Daily (Dec 2026, single source)",
         "notes": "storage, total: https://stats.example/solar/2026; auctions: https://testenergy.example/auctions-2025",
         "facts": ["storage", "auctions", "cap_hist"]}]},
    "players": {"watch_for": ["developer results", "project sales"], "slides": [
        {"type": "doughnut", "title": "Three developers hold 58% of capacity; Sunco alone has 30%",
         "chart_title": ["Share of installed capacity, 2025", "% of 8.9 GW"],
         "slices": [{"label": "Sunco", "value": 2.7}, {"label": "Brightfield", "value": 1.6},
                    {"label": "Gridline", "value": 0.9}, {"label": "Other", "value": 3.7}],
         "centre_value": "8.9 GW", "centre_label": "2025",
         "table": {"header": ["Developer", "GW", "Share"],
                   "rows": [["Sunco", "2.7", "30%"], ["Brightfield", "1.6", "18%"], ["Gridline", "0.9", "10%"], ["Other", "3.7", "42%"]]},
         "so_what": ["The market is concentrated at the top", "A long tail of small developers holds the rest"],
         "sources": "Sources: Sunco investor relations (2025; Brightfield figure is a company's own claim); Test Statistics Office",
         "notes": "sunco, bright, grid, other, total; shares = capacity / 8.9 (our calculation)",
         "facts": ["sunco", "bright", "grid", "other", "total"],
         "derived": [{"value": 30, "from": ["sunco", "total"], "method": "2.7/8.9"},
                     {"value": 18, "from": ["bright", "total"], "method": "1.6/8.9"},
                     {"value": 10, "from": ["grid", "total"], "method": "0.9/8.9"},
                     {"value": 42, "from": ["other", "total"], "method": "3.7/8.9"},
                     {"value": 58, "from": ["sunco", "bright", "grid", "total"], "method": "5.2/8.9"}]},
        {"type": "table", "title": "Sunco leads on scale, Brightfield on growth, Gridline on storage",
         "header": ["Developer", "Capacity 2025", "Focus", "One-line take"],
         "rows": [["Sunco", "2.7 GW", "Utility-scale farms", "Scale leader"],
                  ["Brightfield", "1.6 GW", "Rooftop and commercial", "Fastest grower (company claim)"],
                  ["Gridline", "0.9 GW", "Solar plus storage", "Storage specialist"]],
         "col_widths": [2.1, 1.6, 2.4, 2.4],
         "so_what": ["Scale wins auctions, storage wins evening prices"],
         "sources": "Sources: Sunco investor relations (2025); Test Statistics Office. Takes = our view",
         "notes": "sunco, bright, grid", "facts": ["sunco", "bright", "grid"]},
        {"type": "rating_matrix", "title": "Only Sunco is strong in every segment; the others are specialists",
         "rows": ["Sunco", "Brightfield", "Gridline"], "columns": ["Utility", "Rooftop", "Storage"],
         "cells": ["SSW", "WSN", "WNS"], "footnote": "Ratings are analyst judgement from capacity and project lists",
         "so_what": ["Storage is the open flank for the leader"],
         "sources": "Sources: company reports (2025). Ratings = analyst judgement (weak)",
         "notes": "ratings", "facts": ["ratings"]}]},
}

# fact-base and slide guards
bad = json.loads(json.dumps(FACTS["definition"]))
bad["facts"].append(fact("x1", "A figure from memory", 5.5, url="https://stats.example/x", opened=False))
bad["facts"].append(fact("x2", "From a site not in the config", 7.7, url="https://randomblog.example/post"))
write("markets/solar-test/deck/work/facts/definition.json", bad)
c, o = bd("check-facts", "--market", M, "--chapter", "definition")
check("BD check-facts refuses an unopened fact and a source not in the config",
      c == 1 and "x1: only facts from pages actually opened" in o and "randomblog.example is not a source" in o)
write("markets/solar-test/deck/work/facts/definition.json", FACTS["definition"])
bad_slides = json.loads(json.dumps(SLIDES["definition"]))
bad_slides["slides"][0]["so_what"] = ["The market is worth $4.7B a year"]
write("markets/solar-test/deck/work/slides/definition.json", bad_slides)
c, o = bd("build", "--market", M, "--chapter", "definition", "--no-render")
check("BD build refuses a number that traces to no fact (4.7)", c == 1 and "4.7" in o and "trace to no listed fact" in o)

# chapter 1, then a simulated stop
write("markets/solar-test/deck/work/slides/definition.json", SLIDES["definition"])
c, o = bd("build", "--market", M, "--chapter", "definition")
r1 = json.loads(o[o.index("{"):]) if c == 0 else {}
check("BD chapter 1 built, previews rendered", c == 0 and len(r1.get("previews", [])) == 1)
CHK = "markets/solar-test/deck/work/checks"
c, o = bd("check-round", "--market", M, "--chapter", "definition", "--findings",
          findings_file(CHK, "definition", M, "chapter", 1, 0, 1, chapter="definition"))
check("BD chapter 1 checker round 1 recorded (0 must fix)", c == 0 and "Summary: 0 must fix, 1 should fix" in o)
c, o = bd("chapter-done", "--market", M, "--chapter", "definition")
check("BD chapter 1 done; next is chapter 2", c == 0 and "chapter 'size'" in o)
# --- simulated stop: nothing kept in memory; a new process resumes from build_state.json
c, o = bd("status", "--market", M)
check("BD resume after a stop: status reads build_state.json and points to 'size'",
      c == 0 and "definition    done" in o and "Resume: chapter 'size'" in o)
for ch in ("size", "players"):
    write(f"markets/solar-test/deck/work/facts/{ch}.json", FACTS[ch])
    write(f"markets/solar-test/deck/work/slides/{ch}.json", SLIDES[ch])
    c, o = bd("build", "--market", M, "--chapter", ch)
    if c != 0:
        print(o)
    check(f"BD chapter '{ch}' built (check_deck passes on its slides)", c == 0)
    must = 1 if ch == "size" else 0  # size: a must-fix in round 1, fixed, clean round 2
    bd("check-round", "--market", M, "--chapter", ch, "--findings", findings_file(CHK, ch, M, "chapter", 1, must, chapter=ch))
    if must:
        c, o = bd("chapter-done", "--market", M, "--chapter", ch)
        check("BD a round-1 must-fix blocks chapter-done", c == 1 and "round 2" in o)
        bd("build", "--market", M, "--chapter", ch, "--no-render")
        bd("check-round", "--market", M, "--chapter", ch, "--findings", findings_file(CHK, ch, M, "chapter", 2, 0, chapter=ch))
    c, o = bd("chapter-done", "--market", M, "--chapter", ch)
check("BD all chapters done; next is the storyline", c == 0 and "storyline" in o)

write("markets/solar-test/deck/work/storyline.json", {
    "title": "A fast-growing solar market, led by three developers, that still trails its peers",
    "bottom_line": "Testland's solar capacity doubled in four years, and the next growth comes from storage, where the leader is weakest",
    "rows": [{"chapter": "definition", "label": "Scope", "text": "Grid-connected solar above 1 MW, matching official data"},
             {"chapter": "size", "label": "Size", "text": "8.9 GW in 2025, +21.4% a year; about 12 GW by 2027 (Est.)"},
             {"chapter": "players", "label": "Players", "text": "Three developers hold 58%; storage is the open flank"}],
    "sources": "Sources: Test Statistics Office (Jan 2027); International Energy Body (Dec 2026); company reports. Data to 8 Jan 2027",
    "notes": "Each row links to its chapter"})
c, o = bd("storyline", "--market", M)
c2, o2 = bd("storyline", "--market", M, "--approve")
check("BD storyline checked, then marked final", c == 0 and c2 == 0)
c, o = bd("assemble", "--market", M)
res = json.loads(o[o.index("{"):]) if c == 0 else {}
print("assemble:", {k_: res.get(k_) for k_ in ("deck", "slides", "errors")}, res.get("issues"))
deck_file = Path(res.get("deck", "x"))
check("BD assemble: v1 saved with cover, executive summary, 3 chapters, appendix",
      c == 0 and deck_file.name == "Solar Test Market Report, January 2027 (v1).pptx" and res["slides"] >= 10)
check("BD check_deck on the full test deck: 0 errors", res.get("errors") == 0)
vlog = json.loads((tmp / "markets" / M / "deck" / "versions.json").read_text(encoding="utf-8"))
check("BD versions.json records v1 as a draft", vlog[-1]["version"] == 1 and vlog[-1]["data_cutoff"] == "8 Jan 2027"
      and vlog[-1]["status"] == "draft" and vlog[-1]["published"] is None)
c, o = bd("deck-check", "--market", M, "--findings", findings_file(CHK, "deck", M, "deck", 1, 0, 2))
c2, o2 = bd("deck-done", "--market", M)
check("BD whole-deck round recorded, deck done", c == 0 and c2 == 0 and "Summary: 0 must fix, 2 should fix" in o)
c, o = bd("key-facts", "--market", M)
kf = (tmp / "markets" / M / "deck" / "work" / "deck-key-facts.proposed.md").read_text(encoding="utf-8")
check("BD deck-key-facts proposal: chapters with pages, facts, watch-for, gaps",
      c == 0 and "## p.3 Market definition and scope" in kf and "8.9" in kf and "Watch for:" in kf
      and "Rooftop share of capacity" in kf)

previews = sorted((tmp / "markets" / M / "deck" / "work" / "previews" / "final").glob("slide*.png"),
                  key=lambda p: int(p.stem[5:]))
out_dir = None
if previews:
    from PIL import Image, ImageDraw
    ims = [Image.open(p).resize((640, 360)) for p in previews]
    cols = 3
    rows_ = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 650, rows_ * 385), "white")
    d = ImageDraw.Draw(sheet)
    for i, im in enumerate(ims):
        x, y = (i % cols) * 650, (i // cols) * 385
        sheet.paste(im, (x, y + 20))
        d.text((x + 4, y + 4), previews[i].stem, fill="black")
    out_dir = Path(tempfile.gettempdir()) / "market_agent_test_deck_previews"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir()
    sheet.save(out_dir / "test_deck_contact_sheet.png")
    for p in previews:
        shutil.copy(p, out_dir / p.name)
    shutil.copy(deck_file, out_dir / deck_file.name)
check("BD previews of every slide of the test deck", len(previews) == res.get("slides"))
c, o = bd("report", "--market", M)
check("BD report: draft, no unresolved must-fix, 5 rounds quoted, weak data",
      c == 0 and "DRAFT" in o and "## Unresolved must-fix\n\n- none" in o and o.count('"Summary: ') == 5
      and "company's own claim" in o)
c, o = bd("publish", "--market", M)
vlog = json.loads((tmp / "markets" / M / "deck" / "versions.json").read_text(encoding="utf-8"))
check("BD publish (after Michael's OK): versions.json 'published', deck-key-facts.md saved",
      c == 0 and vlog[-1]["status"] == "published" and vlog[-1]["published"]
      and (tmp / "markets" / M / "deck" / "deck-key-facts.md").exists())

if not KEEP:
    shutil.rmtree(tmp, ignore_errors=True)
print("=== New-market and build-deck test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
if out_dir:
    print(f"Previews and the test deck: {out_dir}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
