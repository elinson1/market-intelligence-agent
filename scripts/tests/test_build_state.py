"""Test /build-deck's build_state.json: resume, checker rounds, findings integrity, migration.

No web, no Claude, no rendering: a temporary copy of the scripts and settings, a made-up
market with three small text chapters, and canned checker findings files. Every step
runs the real build_deck.py command line in a fresh process, so "resume" means a new
process reading only what is on disk.

  A. init writes build_state.json (all chapters pending); plan.json keeps no status
  B. checker rounds: chapter-done before a round refused; a findings file at the wrong
     path, with the wrong header, or without one Summary line refused; round 1 with a
     must-fix: chapter-done refused, chapter-done --accept-open refused in round 1; a
     round right after a round (no fix built) refused; a stale build (slides changed
     after the build) refused; round 2 with a must-fix leaves the chapter awaiting
     Michael (status resumes at the next chapter, the report lists it), closes only with
     --accept-open and is then recorded as unresolved; round 3 refused; round 2 after a
     clean round 1 refused
  C. integrity: a findings file changed after check-round is detected (status warning,
     chapter-done refused, report says CHANGED); restoring it clears the problem
  D. resume: after a stop with chapter 1 done and chapter 2 built, a new process resumes
     at chapter 2, step 'built'; after a stop mid-fix, at step 'checked'
  E. a damaged build_state.json stops with a clear error and is not overwritten
  F. report: Unresolved must-fix first, the checker's Summary line quoted for every round
  G. migration from a plan.json build: status refuses and points to migrate; migrate
     prints and writes nothing; --write writes the mapped steps; a second migrate refused
  H. the storyline is refused while a chapter is not done
  I. specs/deck-spec.md is the extract of the current Market Report Deck Spec.docx
     (its source-sha256 matches the .docx)

Usage:  py scripts/tests/test_build_state.py
Exit code 0 if every check passes, 1 otherwise.
"""
import hashlib
import json
import re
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

tmp = Path(tempfile.mkdtemp(prefix="buildstate_"))
shutil.copytree(REAL_ROOT / "scripts", tmp / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
(tmp / ".claude").mkdir()
shutil.copy(REAL_ROOT / ".claude" / "settings.json", tmp / ".claude" / "settings.json")
(tmp / "logs").mkdir()
M = "state-test"
mdir = tmp / "markets" / M
work = mdir / "deck" / "work"
checks = []


def check(name, good):
    checks.append((name, bool(good)))


def bd(*args):
    r = subprocess.run([sys.executable, "-X", "utf8", "scripts/deck/build_deck.py", *args, "--market", M], cwd=tmp,
                       capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    return str(p)


def findings(name, rnd, must, should=0, michael=0, mode="chapter"):
    """A checker reply in the checker's format, saved where check-round expects it."""
    head = f"# Checker findings: {mode} {M}{'' if mode == 'deck' else ' ' + name} round {rnd}"
    body = "\n".join(f"{i}. **Finding {i}**\n   - Severity: must fix" for i in range(1, must + 1)) or "No findings"
    text = (f"{head}\nReviewed: test files  |  Pages opened: 1 (1 matched, 0 mismatched, 0 unreachable)\n\n{body}\n\n"
            f"Earlier findings: none\nSummary: {must} must fix, {should} should fix, {michael} for Michael to decide\n")
    return write(work / "checks" / f"{name}.r{rnd}.md", text)


def state():
    return json.loads((work / "build_state.json").read_text(encoding="utf-8"))


(mdir).mkdir(parents=True)
(mdir / "config.yaml").write_text("""market_id: state-test
market_name: State Test Market
region: {market_region: Testland, company_origin: Any}
keywords: {solar: {en: [solar power]}}
source_domains: {Test Statistics Office: [stats.example]}
deck_sources: [{name: Test Statistics Office, domain: stats.example, use: data}]
""", encoding="utf-8")


def chapter_files(key, title):
    write(work / "facts" / f"{key}.json", {"facts": [{
        "id": "scope", "claim": f"Scope of the {key} chapter", "value": "definition", "unit": "", "as_of": "2025",
        "source": "Test Statistics Office", "url": f"https://stats.example/{key}", "opened": True,
        "opened_on": "2027-01-08", "tier": "official", "reliability": "medium", "weak_flags": ["single source"]}],
        "gaps": [{"item": f"{key} gap", "why": "not disclosed"}]})
    write(work / "slides" / f"{key}.json", {"watch_for": ["news"], "slides": [{
        "type": "text_columns", "title": title,
        "columns": [{"heading": "What", "bullets": ["Utility-scale solar", "Grid connected"]},
                    {"heading": "Why", "bullets": ["Official data", "Clear scope"]}],
        "so_what": ["The scope matches the official series"], "sources": "Sources: Test Statistics Office (Jan 2027)",
        "notes": f"Scope: https://stats.example/{key}", "facts": ["scope"]}]})


try:
    # ---------------------------------------------------------------- A
    c, o = bd("init", "--title", "The Testland solar market", "--date", "January 2027",
              "--chapters", "definition,size,segments")
    plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    check("A init writes build_state.json, every chapter pending, plan.json without status",
          c == 0 and (work / "build_state.json").exists()
          and all(r["step"] == "pending" for r in state()["chapters"].values())
          and not any("status" in ch for ch in plan["chapters"]))
    check("A a new build is marked sources_required", plan.get("sources_required") is True)
    # these canned facts have no saved copies (test_sources.py covers those): an older-style build
    plan.pop("sources_required")
    (work / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
    for key, title in (("definition", "Grid-connected solar above 1 MW is the market, matching the official series"),
                       ("size", "The market is sized from the official series, the only complete source"),
                       ("segments", "Utility-scale solar is the core segment, rooftop is the growth edge")):
        chapter_files(key, title)

    # ---------------------------------------------------------------- B: chapter 1 (definition)
    c, o = bd("build", "--chapter", "definition", "--no-render")
    check("B build: chapter 1 'built', input hash recorded",
          c == 0 and state()["chapters"]["definition"]["step"] == "built"
          and len(state()["chapters"]["definition"].get("input_hash", "")) == 64)
    c, o = bd("chapter-done", "--chapter", "definition")
    check("B chapter-done before any checker round refused", c == 1 and "no checker round" in o)
    other = write(work / "elsewhere.md", "x")
    c, o = bd("check-round", "--chapter", "definition", "--findings", other)
    check("B check-round with the findings file at the wrong path refused",
          c == 1 and "checks/definition.r1.md" in o)
    p = findings("definition", 2, 1)  # a round-2 header ...
    Path(p).rename(work / "checks" / "definition.r1.md")  # ... saved as round 1
    c, o = bd("check-round", "--chapter", "definition", "--findings", str(work / "checks" / "definition.r1.md"))
    check("B check-round with the wrong header (round 2 text saved as r1) refused",
          c == 1 and "the first line must be" in o)
    write(work / "checks" / "definition.r1.md", f"# Checker findings: chapter {M} definition round 1\n1. something\n")
    c, o = bd("check-round", "--chapter", "definition", "--findings", str(work / "checks" / "definition.r1.md"))
    check("B check-round without a Summary line refused", c == 1 and "exactly one 'Summary:" in o)
    f1 = findings("definition", 1, 1, 2, 1)
    c, o = bd("check-round", "--chapter", "definition", "--findings", f1)
    st = state()["chapters"]["definition"]
    check("B round 1 recorded: step 'checked', sha256 and the Summary line verbatim",
          c == 0 and st["step"] == "checked" and st["checks"][0]["sha256"] == hashlib.sha256(Path(f1).read_bytes()).hexdigest()
          and st["checks"][0]["summary"] == "Summary: 1 must fix, 2 should fix, 1 for Michael to decide")
    c, o = bd("chapter-done", "--chapter", "definition")
    check("B chapter-done with a round-1 must-fix refused (fix, build, round 2)",
          c == 1 and "run checker round 2" in o)
    c, o = bd("chapter-done", "--chapter", "definition", "--accept-open")
    check("B chapter-done --accept-open refused in round 1",
          c == 1 and "--accept-open is allowed only after round 2" in o
          and state()["chapters"]["definition"]["step"] == "checked")
    f2 = findings("definition", 2, 1)
    c, o = bd("check-round", "--chapter", "definition", "--findings", f2)
    check("B round 2 right after round 1 (no fix built) refused", c == 1 and "right after a build" in o)
    c, o = bd("build", "--chapter", "definition", "--no-render")
    check("B the build after round 1 is the fix: step 'fixed'", c == 0 and state()["chapters"]["definition"]["step"] == "fixed")
    sl = work / "slides" / "definition.json"
    good = sl.read_text(encoding="utf-8")
    sl.write_text(good.replace("Clear scope", "Clear scope and limits"), encoding="utf-8")
    c, o = bd("check-round", "--chapter", "definition", "--findings", f2)
    check("B a stale build (slides changed after it) refused", c == 1 and "changed after the last build" in o)
    sl.write_text(good, encoding="utf-8")
    c, o = bd("check-round", "--chapter", "definition", "--findings", f2)
    check("B round 2 recorded after the fix build", c == 0 and state()["chapters"]["definition"]["step"] == "checked")
    c, o = bd("chapter-done", "--chapter", "definition")
    check("B round 2 with a must-fix: chapter-done without --accept-open refused",
          c == 1 and "--accept-open" in o and "Unresolved must-fix" in o)
    c, o = bd("status")
    check("B round 2 with a must-fix: status skips it (awaiting Michael) and resumes at the next chapter",
          c == 0 and "Resume: chapter 'size'" in o and "awaiting Michael: definition" in o)
    c, o = bd("report")
    check("B ... and the report lists it under Unresolved must-fix as AWAITING MICHAEL",
          "- definition: 1 must-fix open after round 2" in o and "AWAITING MICHAEL" in o)
    c, o = bd("chapter-done", "--chapter", "definition", "--accept-open")
    un = state()["chapters"]["definition"].get("unresolved_must_fix") or {}
    check("B round 2 --accept-open closes it, recorded as unresolved must-fix",
          c == 0 and state()["chapters"]["definition"]["step"] == "done" and un.get("count") == 1)
    c, o = bd("check-round", "--chapter", "definition", "--findings", findings("definition", 3, 0))
    check("B a round on a done chapter refused (no round 3)", c == 1 and "'done'" in o)

    # ---------------------------------------------------------------- D: stop after chapter 2 is built
    c, o = bd("build", "--chapter", "size", "--no-render")
    c, o = bd("status")  # a new process: only what is on disk
    check("D resume after a stop: chapter 1 done, chapter 2 built -> 'size', step 'built'",
          c == 0 and "Resume: chapter 'size'" in o and "step 'built'" in o and "definition    done" in o)

    # ---------------------------------------------------------------- C: integrity
    fs1 = findings("size", 1, 1)
    c, o = bd("check-round", "--chapter", "size", "--findings", fs1)
    c, o = bd("status")
    check("D resume mid-fix: 'size', step 'checked', fix then round 2",
          "step 'checked'" in o and "then checker round 2" in o)
    original = Path(fs1).read_text(encoding="utf-8")
    Path(fs1).write_text(original.replace("Summary: 1 must fix", "Summary: 0 must fix"), encoding="utf-8")
    c, o = bd("status")
    check("C a findings file changed after check-round: status warns", "WARNING: findings file" in o and "size.r1.md" in o)
    c, o = bd("chapter-done", "--chapter", "size")
    check("C ... and chapter-done is refused", c == 1 and "changed after check-round" in o)
    c, o = bd("report")
    check("C ... and the report says CHANGED", "CHANGED OR MISSING" in o and "size.r1.md" in o)
    Path(fs1).write_text(original, encoding="utf-8")
    c, o = bd("status")
    check("C restoring the checker's text clears it", "WARNING: findings file" not in o)
    bd("build", "--chapter", "size", "--no-render")
    c, o = bd("check-round", "--chapter", "size", "--findings", findings("size", 2, 0, 1))
    bd("build", "--chapter", "size", "--no-render")  # fixes for the should-fix
    c, o = bd("check-round", "--chapter", "size", "--findings", findings("size", 3, 0))
    check("B round 3 refused (2 rounds at most)", c == 1 and "already had 2 checker rounds" in o)
    c, o = bd("chapter-done", "--chapter", "size")
    check("B chapter 2 closes after a clean round 2", c == 0 and state()["chapters"]["size"]["step"] == "done")

    # chapter 3: clean round 1, then a round 2 is refused
    bd("build", "--chapter", "segments", "--no-render")
    bd("check-round", "--chapter", "segments", "--findings", findings("segments", 1, 0, 1, 1))
    bd("build", "--chapter", "segments", "--no-render")
    c, o = bd("check-round", "--chapter", "segments", "--findings", findings("segments", 2, 0))
    check("B round 2 after a round 1 with no must-fix refused", c == 1 and "round 1 had none" in o)

    # ---------------------------------------------------------------- H
    write(work / "storyline.json", {"title": "t", "bottom_line": "b", "rows": [], "sources": "Sources: x; Data to 1 Jan 2027"})
    c, o = bd("storyline")
    check("H the storyline is refused while a chapter is not done", c == 1 and "not done yet" in o and "segments" in o)
    c, o = bd("chapter-done", "--chapter", "segments")
    check("B chapter 3 closes after its clean round 1 (fix built)", c == 0)

    # ---------------------------------------------------------------- F
    c, o = bd("report")
    first = o.index("## Unresolved must-fix")
    check("F report: 'Unresolved must-fix' comes first and names chapter 1",
          c == 0 and first < o.index("## Checker rounds") and "- definition: 1 must-fix open after round 2" in o)
    quoted = re.findall(r'round \d+: "(Summary: [^"]+)"', o)
    check("F report quotes the checker's Summary line for every round (5 rounds)",
          len(quoted) == 5 and "Summary: 1 must fix, 2 should fix, 1 for Michael to decide" in quoted)
    check("F report lists weak data and gaps", "single source" in o and "definition gap" in o)
    check("F report proposes allow lines for domains outside settings.json",
          '"WebFetch(domain:stats.example)",' in o)

    # ---------------------------------------------------------------- E
    good_state = (work / "build_state.json").read_bytes()
    (work / "build_state.json").write_bytes(good_state[: len(good_state) // 2])
    damaged = (work / "build_state.json").read_bytes()
    c, o = bd("status")
    c2, o2 = bd("build", "--chapter", "size", "--no-render")
    check("E a damaged build_state.json: clear error, no restart, file not overwritten",
          c == 1 and "is damaged" in o and c2 == 1 and (work / "build_state.json").read_bytes() == damaged)
    (work / "build_state.json").write_bytes(good_state)

    # ---------------------------------------------------------------- G: migration
    (work / "build_state.json").unlink()
    plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    for ch, s_ in zip(plan["chapters"], ("approved", "built", "pending")):
        ch["status"] = s_
        if s_ != "pending":
            ch["built"] = "2027-01-01T10:00:00"
        if s_ == "approved":
            ch["approved"] = "2027-01-01T11:00:00"
    (work / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
    c, o = bd("status")
    check("G a plan.json build: status refuses and points to migrate", c == 1 and "migrate" in o)
    c, o = bd("migrate")
    check("G migrate prints the state and writes nothing",
          c == 0 and '"step": "done"' in o and not (work / "build_state.json").exists() and "Would write" in o)
    c, o = bd("migrate", "--write")
    st = state() if (work / "build_state.json").exists() else {"chapters": {}}
    check("G migrate --write: approved -> done, built -> built, pending -> pending",
          c == 0 and [st["chapters"][k_]["step"] for k_ in ("definition", "size", "segments")] == ["done", "built", "pending"]
          and st["chapters"]["definition"].get("approved_by", "").startswith("Michael"))
    c, o = bd("status")
    check("G after migration, status resumes at the first unfinished chapter",
          c == 0 and "Resume: chapter 'size'" in o)
    c, o = bd("migrate")
    check("G a second migrate refused (the state exists)", c == 1 and "already exists" in o)

    # ---------------------------------------------------------------- I
    spec_md = REAL_ROOT / "specs" / "deck-spec.md"
    docx = REAL_ROOT / "specs" / "Market Report Deck Spec.docx"
    m = re.search(r"source-sha256: ([0-9a-f]{64})", spec_md.read_text(encoding="utf-8")) if spec_md.exists() else None
    check("I specs/deck-spec.md matches the current Market Report Deck Spec.docx (re-extract if it changed)",
          m and m.group(1) == hashlib.sha256(docx.read_bytes()).hexdigest())
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("=== Build-state test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
