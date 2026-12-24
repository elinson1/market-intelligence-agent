"""Test /update-deck --from-build and the appendix merged by source.

No web, no Claude, no rendering: a temporary copy of the scripts and settings, a made-up
market built and published as v1 with build_deck.py (three small text chapters, canned
checker findings), then v2 made with update_deck.py from the build's JSON.

  A. appendix (v1): one row per source document (two source names, one URL), sources
     only of facts a slide uses (a fact on no slide adds nothing), rated by source type
     (official body and company filing High, even with a weak-data flag; press and a
     company's own claim Low), the weak-data flags in their own column
  B. from-build: base/ and build/ copies of facts, slides, storyline and plan; a second
     from-build refused; build --from-build refuses a number that traces to no fact, then
     builds the candidate (check_deck 0 errors), state.json mode from-build
  C. text-diff: every changed slide-text line listed; without a change map all are
     UNTIED; with one, the mapped change is tied to its finding and the other stays UNTIED
  D. publish (from-build): refused without a checker round; after a clean round: v2 in
     deck/, v1 in archive/, versions.json mode from-build with the checker's Summary line,
     work/ JSON is the edited version, base/ keeps v1's, build_state.json names v2

Usage:  py scripts/tests/test_update_from_build.py
Exit code 0 if every check passes, 1 otherwise.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[2]

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

tmp = Path(tempfile.mkdtemp(prefix="fromBuild_"))
shutil.copytree(REAL_ROOT / "scripts", tmp / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
(tmp / ".claude").mkdir()
shutil.copy(REAL_ROOT / ".claude" / "settings.json", tmp / ".claude" / "settings.json")
(tmp / "logs").mkdir()
M = "fb-test"
mdir = tmp / "markets" / M
work = mdir / "deck" / "work"
checks = []


def check(name, good):
    checks.append((name, bool(good)))


def run(script, *args):
    r = subprocess.run([sys.executable, "-X", "utf8", script, *args, "--market", M], cwd=tmp,
                       capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def bd(*a):
    return run("scripts/deck/build_deck.py", *a)


def ud(*a):
    return run("scripts/deck/update_deck.py", *a)


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    return str(p)


def findings(path, header, must=0):
    return write(path, f"{header}\nReviewed: test\n\nNo findings\n\nSummary: {must} must fix, 0 should fix, "
                       f"0 for Michael to decide\n")


def fact(i, source, rel="high", url="https://stats.example/report.pdf", tier="official", **kw):
    return {"id": i, "claim": f"Claim {i}", "value": "definition", "unit": "", "as_of": "2025", "source": source,
            "url": url, "opened": True, "opened_on": "2027-01-08", "tier": tier, "reliability": rel, **kw}


def slides(title, fact_ids):
    return {"watch_for": ["news"], "slides": [{
        "type": "text_columns", "title": title,
        "columns": [{"heading": "What", "bullets": ["Utility-scale solar", "Grid connected"]},
                    {"heading": "Why", "bullets": ["Official data", "Clear scope"]}],
        "so_what": ["The scope matches the official series"], "sources": "Sources: Test Office (Jan 2027)",
        "notes": "Scope: https://stats.example/report.pdf", "facts": fact_ids}]}


try:
    mdir.mkdir(parents=True)
    (mdir / "config.yaml").write_text("""market_id: fb-test
market_name: From Build Test Market
region: {market_region: Testland, company_origin: Any}
keywords: {solar: {en: [solar power]}}
source_domains: {Test Office: [stats.example], Test Daily: [daily.example]}
deck_sources: [{name: Test Office, domain: stats.example, use: data}]
""", encoding="utf-8")
    c, o = bd("init", "--title", "The Testland market", "--date", "January 2027", "--chapters", "definition,size,segments")
    # an older-style build like renewables v1: facts without saved copies (test_sources.py covers those)
    _plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    _plan.pop("sources_required", None)
    write(work / "plan.json", _plan)
    FACTS = {
        "definition": [fact("d1", "Test Office report (Sep 2025)"),
                       fact("d2", "Test Daily", url="https://daily.example/a", rel="medium", tier="press"),
                       fact("d3", "Sunco annual report 2025", url="https://daily.example/sunco-ar.pdf", tier="company"),
                       fact("d4", "Sunco investor presentation", url="https://daily.example/sunco-pres.pdf",
                            tier="company", weak_flags=["company's own claim"])],
        "size": [fact("s1", "Test Office, 2025 report"),
                 fact("s2", "Test Office report (Sep 2025)", weak_flags=["read off a chart"]),
                 fact("s9", "Unused Source", url="https://daily.example/unused")],   # on no slide
        "segments": [fact("g1", "Test Office report (Sep 2025)")],
    }
    SLIDE_FACTS = {"definition": ["d1", "d2", "d3", "d4"], "size": ["s1", "s2"], "segments": ["g1"]}
    TITLES = {"definition": "Grid-connected solar is the market, matching the official series",
              "size": "The market is sized from the official series, the only complete source",
              "segments": "Utility-scale solar is the core segment, rooftop is the growth edge"}
    for key in ("definition", "size", "segments"):
        write(work / "facts" / f"{key}.json", {"facts": FACTS[key], "gaps": []})
        write(work / "slides" / f"{key}.json", slides(TITLES[key], SLIDE_FACTS[key]))
        bd("build", "--chapter", key, "--no-render")
        bd("check-round", "--chapter", key, "--findings",
           findings(work / "checks" / f"{key}.r1.md", f"# Checker findings: chapter {M} {key} round 1"))
        bd("chapter-done", "--chapter", key)
    write(work / "storyline.json", {"title": "A small test market", "bottom_line": "Testing",
                                     "rows": [{"chapter": k_, "label": k_.title(), "text": "So what"} for k_ in
                                              ("definition", "size", "segments")],
                                     "sources": "Sources: Test Office; Data to 8 Jan 2027"})
    bd("storyline", "--approve")
    c, o = bd("assemble", "--no-render")
    res = json.loads(o[o.index("{"):]) if c == 0 else {}
    v1 = Path(res.get("deck", "missing"))
    from pptx import Presentation
    app = ["\n".join(" | ".join(c_.text for c_ in row.cells) for row in sh.table.rows)
           for s in Presentation(v1).slides for sh in s.shapes if sh.has_table] if v1.exists() else []
    app_text = "\n".join(app)
    check("A v1 assembled (check_deck 0 errors)", c == 0 and res.get("errors") == 0)
    check("A appendix: the Test Office report is one row (two names, one URL)",
          app_text.count("Test Office") == 1 and "Test Office, 2025 report" in app_text)
    check("A appendix: a source used on no slide is not listed", "Unused Source" not in app_text)
    rows = {ln.split(" | ")[0]: ln.split(" | ") for ln in app_text.splitlines() if " | " in ln}

    def rated(name):
        return next((r[2:] for n, r in rows.items() if n.startswith(name)), None)
    check("A appendix: rated by source type; weak-data flags in their own column",
          rated("Test Office") == ["High", "read off a chart"] and rated("Test Daily") == ["Low", "none"]
          and rated("Sunco annual report") == ["High", "none"]
          and rated("Sunco investor presentation") == ["Low", "company's own claim"] and "Medium" not in app_text)
    bd("deck-check", "--findings", findings(work / "checks" / "deck.r1.md", f"# Checker findings: deck {M} round 1"))
    bd("deck-done")
    bd("key-facts")
    c, o = bd("publish")
    if c:
        print("v1 publish:", o)
    check("A v1 published", c == 0)

    # ---------------------------------------------------------------- B
    c, o = ud("from-build")
    if c:
        print("from-build:", o)
    wd = mdir / "deck" / "work" / "update_v2"
    check("B from-build: base/ and build/ hold facts, slides, storyline and plan",
          c == 0 and all((wd / s / x).exists() for s in ("base", "build") for x in ("facts", "slides", "storyline.json",
                                                                                    "plan.json")))
    c, o = ud("from-build")
    check("B a second from-build is refused", c == 1 and "already started" in o)
    sl = wd / "build" / "slides" / "size.json"
    spec = json.loads(sl.read_text(encoding="utf-8"))
    spec["slides"][0]["so_what"] = ["The market is worth $4.7B a year"]
    write(sl, spec)
    c, o = ud("build", "--from-build", "--no-render")
    check("B build --from-build refuses a number that traces to no fact", c == 1 and "4.7" in o)
    spec["slides"][0]["so_what"] = ["The scope matches the official series"]
    spec["slides"][0]["title"] = "The market is sized only from the official series (finding 1)"
    write(sl, spec)
    sg = wd / "build" / "slides" / "segments.json"
    spec2 = json.loads(sg.read_text(encoding="utf-8"))
    spec2["slides"][0]["columns"][1]["bullets"][1] = "Clear and stable scope"
    write(sg, spec2)
    plan = json.loads((wd / "build" / "plan.json").read_text(encoding="utf-8"))
    plan["deviations"] = [{"date": "2027-01-10", "slide": "segments", "what": "no icons", "decided_by": "Michael"}]
    write(wd / "build" / "plan.json", plan)
    c, o = ud("build", "--from-build", "--no-render")
    r = json.loads(o[o.index("{"):]) if c == 0 else {}
    st = json.loads((wd / "state.json").read_text(encoding="utf-8")) if (wd / "state.json").exists() else {}
    check("B build --from-build: candidate with 0 check_deck errors, state mode from-build",
          c == 0 and r.get("errors") == 0 and (wd / "candidate.pptx").exists() and st.get("mode") == "from-build")

    # ---------------------------------------------------------------- C
    c, o = ud("text-diff")
    diff = (wd / "text_diff.md").read_text(encoding="utf-8") if (wd / "text_diff.md").exists() else ""
    check("C text-diff without a change map: the changes are listed, all UNTIED",
          c == 0 and "finding 1)" in diff and "Clear and stable scope" in diff and "[finding" not in diff
          and diff.count("UNTIED") >= 2)
    write(wd / "change_map.json", [{"tracker": "MARKET SIZE", "contains": "official series", "finding": "1"}])
    c, o = ud("text-diff")
    diff = (wd / "text_diff.md").read_text(encoding="utf-8")
    tied = [ln for ln in diff.splitlines() if "[finding 1]" in ln]
    untied = [ln for ln in diff.splitlines() if "UNTIED" in ln and ln.startswith("- ")]
    check("C with a change map: the size title change is tied to finding 1, the segments change stays UNTIED",
          tied and all("Clear and stable scope" in ln or "Clear scope" in ln for ln in untied) and untied)

    # ---------------------------------------------------------------- D
    c, o = ud("publish")
    check("D publish refused without a checker round", c == 1 and "no checker round" in o)
    c, o = ud("check-round", "--findings", findings(wd / "checks" / "deck.r1.md", f"# Checker findings: deck {M} round 1"))
    check("D checker round recorded", c == 0 and "Round 1 recorded" in o)
    c, o = ud("publish")
    log = json.loads((mdir / "deck" / "versions.json").read_text(encoding="utf-8"))
    deck_files = sorted(p.name for p in (mdir / "deck").glob("*.pptx"))
    check("D publish: v2 in deck/, v1 in archive/",
          c == 0 and any("(v2)" in n for n in deck_files) and not any("(v1)" in n for n in deck_files)
          and (mdir / "deck" / "archive" / v1.name).exists())
    check("D versions.json: v2 mode from-build with the checker's Summary line",
          log[-1]["version"] == 2 and log[-1].get("mode") == "from-build"
          and log[-1]["checker"] == ["Summary: 0 must fix, 0 should fix, 0 for Michael to decide"])
    wslides = json.loads((work / "slides" / "size.json").read_text(encoding="utf-8"))
    bslides = json.loads((wd / "base" / "slides" / "size.json").read_text(encoding="utf-8"))
    wplan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    check("D work/ JSON is the edited version (title, plan deviation); base/ keeps v1's",
          "(finding 1)" in wslides["slides"][0]["title"] and "(finding 1)" not in bslides["slides"][0]["title"]
          and wplan.get("deviations"))
    bstate = json.loads((work / "build_state.json").read_text(encoding="utf-8"))
    check("D build_state.json names v2 as the deck", "(v2)" in bstate["deck"]["file"] and bstate["deck"].get("version") == 2)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("=== Update from build test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
