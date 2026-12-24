"""
update_deck.py - tools for /update-deck: a new deck version with only the approved
slide changes.

  status   current version, its date and data cut-off
             py scripts/deck/update_deck.py status --market israeli-credit
  show     the text and speaker notes of some slides of the current version
             py scripts/deck/update_deck.py show --market israeli-credit --slides 6,12
  impact   Deck impact items from the digests since the current version, by slide
             py scripts/deck/update_deck.py impact --market israeli-credit [--since 2026-11-19]
           writes markets/<id>/deck/work/update_v<N+1>/impact.json
  build    a candidate vN+1 from the current version + an approved changes file:
           only the listed edits, every edit must match exactly once (or nothing is
           written), fonts switched to Aptos if asked; then the pre-publish checks and
           PNG previews of the changed slides
             py scripts/deck/update_deck.py build --market israeli-credit --changes <changes.json>
           writes markets/<id>/deck/work/update_v<N+1>/candidate.pptx, check.txt, previews/
  restyle  a look-only pass on the CURRENT version (no new version number): colour map
           and italic fixes; candidate + before/after previews of affected slides
             py scripts/deck/update_deck.py restyle --market israeli-credit --spec <restyle.json>
           restyle.json: {"colours": {"14263D": "0B2545"}, "italic": [{"slide": 4, "text": "Est."}]}
  restyle-publish  after approval: backs up the current file to archive/ ("... before
           restyle <date>.pptx"), replaces it with the candidate, records the pass
  from-build  for a deck made by /build-deck, when the update goes beyond text edits
           (charts, the appendix, many slides): copies the build's facts, slides, storyline
           and plan to work/update_v<N+1>/base/ (kept as they were) and .../build/ (to edit)
             py scripts/deck/update_deck.py from-build --market israel-renewables
  build --from-build   the candidate regenerated from update_v<N+1>/build/ with build_deck's
           own generators (every number traced to a fact, saved copies and quotes checked,
           appendix rebuilt); previews of every slide
             py scripts/deck/update_deck.py build --market israel-renewables --from-build
  text-diff  every slide-text change between vN and the candidate (dump_deck), each tied to
           a finding in update_v<N+1>/change_map.json or listed as UNTIED: Michael approves
           each untied change (writes update_v<N+1>/text_diff.md)
             py scripts/deck/update_deck.py text-diff --market israel-renewables
  check-round  records a checker round on the candidate (the checker's output saved verbatim
           as update_v<N+1>/checks/deck.r<N>.md): its SHA-256, Summary line and the
           candidate's SHA-256. Round 2 only after a round 1 with must-fix findings
             py scripts/deck/update_deck.py check-round --market <id> --findings <file>
  publish  only when Michael says so: moves vN to deck/archive/, puts the candidate in
           deck/ as "<name> (vN+1).pptx", records it in deck/versions.json (with the
           checker's Summary lines). Refused without a checker round, if a findings file
           changed, with must-fix findings open (--accept-open: only after round 2, and
           only on Michael's instruction), or if the candidate changed after its last checker
           round (--accept-changed: only on Michael's instruction). From a --from-build update it also makes the
           build's JSON (work/facts, slides, storyline, plan) the edited version
             py scripts/deck/update_deck.py publish --market israeli-credit

A /build-deck build in deck/work/build_state.json that is not finished (a chapter or the
whole-deck check not done) stops every command but status: finish the build first. A
finished build whose deck is still a draft (not published) gives a warning only.

changes.json:
{
  "font": "Aptos",                       (optional: switch every font in the deck)
  "data_cutoff": "29 Nov 2026",          (recorded in versions.json)
  "slides": [
    {"slide": 12, "edits": [
       {"op": "replace", "old": "text inside one run", "new": "new text", "italic": false},
                                          ("italic" optional: set the run's italics)
       {"op": "replace_shape", "contains": "unique text in the shape", "text": "whole new text"},
       {"op": "notes_append", "text": "Update v5 (29 Nov 2026): ... source URL"},
       {"op": "notes_replace", "old": "...", "new": "..."}
    ]}
  ]
}
"replace" works inside runs and table cells and keeps each run's format;
"replace_shape" replaces a whole text box with the format of its first run.
"""
import argparse
import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

from pptx import Presentation

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import deck_kit  # noqa: E402
import check_deck  # noqa: E402
import findings as fnd  # noqa: E402  (scripts/findings.py)

ROOT = HERE.parent.parent
VERSION_RE = re.compile(r"\(v(\d+)\)\.pptx$")
MAX_ROUNDS = 2
BUILD_JSON = ("facts", "slides", "storyline.json", "plan.json")


class UpdateError(Exception):
    pass


def deck_dir(market):
    return ROOT / "markets" / market / "deck"


def build_state_check(market):
    """(refusal, warning) from /build-deck's deck/work/build_state.json; (None, None) if none."""
    p = deck_dir(market) / "work" / "build_state.json"
    if not p.exists():
        return None, None
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
        chapters, deck = st["chapters"], st["deck"]
    except (ValueError, KeyError, TypeError) as exc:
        return f"{p.relative_to(ROOT)} cannot be read ({type(exc).__name__}); fix it before updating the deck", None
    open_ = [k for k, r in chapters.items() if r.get("step") != "done"]
    if open_ or deck.get("step") != "done":
        return (f"a /build-deck build is not finished (chapters not done: {open_ or 'none'}; whole-deck check: "
                f"{deck.get('step')}). Finish it with /build-deck before /update-deck"), None
    if not deck.get("published"):
        return None, (f"the deck from /build-deck ({deck.get('file')}) is still a draft: Michael has not approved "
                      f"publishing it")
    return None, None


def current_version(market):
    """(path, version number) of the newest deck in markets/<id>/deck/."""
    decks = [(int(VERSION_RE.search(p.name).group(1)), p) for p in deck_dir(market).glob("*.pptx")
             if VERSION_RE.search(p.name)]
    if not decks:
        raise UpdateError(f"no deck '<name> (vN).pptx' in {deck_dir(market)}")
    n, p = max(decks)
    return p, n


def versions_log(market):
    path = deck_dir(market) / "versions.json"
    return path, (json.loads(path.read_text(encoding="utf-8")) if path.exists() else [])


def version_info(market):
    path, n = current_version(market)
    _, log = versions_log(market)
    entry = next((e for e in log if e.get("version") == n), None)
    made = entry["date"] if entry else date.fromtimestamp(path.stat().st_mtime).isoformat()
    cutoff = entry.get("data_cutoff") if entry else None
    if not cutoff:
        kf = deck_dir(market) / "deck-key-facts.md"
        m = re.search(r"(?:data to|cut-off:[^\n]*? to) ([0-9]{1,2} \w+ [0-9]{4})",
                      kf.read_text(encoding="utf-8"), re.I) if kf.exists() else None
        cutoff = m.group(1) if m else "unknown"
    return {"file": path.name, "version": n, "date": made, "data_cutoff": cutoff,
            "source": "versions.json" if entry else "file date and deck-key-facts.md"}


def work_dir(market, n_next):
    d = deck_dir(market) / "work" / f"update_v{n_next}"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- impact
def impact(market, since=None):
    from history import DigestParser, is_test_digest  # scripts/history.py
    info = version_info(market)
    since = since or info["date"]
    items = []
    for f in sorted((ROOT / "markets" / market / "digests").glob("*_digest.html")):
        d = f.name[:10]
        if d <= since or is_test_digest(f):  # a no-record test digest nobody received
            continue
        p = DigestParser()
        p.feed(f.read_text(encoding="utf-8"))
        for it in p.items:
            if it["section"] != "Deck impact":
                continue
            m = re.search(r"\bp\.\s*(\d+)", it["text"])
            items.append({"digest": d, "slide": int(m.group(1)) if m else None,
                          "text": it["text"], "links": it["links"]})
    return info, since, items


# ---------------------------------------------------------------- build
def _apply_edit(slide, edit, slide_no):
    op = edit["op"]
    if op == "replace":
        hits = []
        for sh in slide.shapes:
            frames = [sh.text_frame] if sh.has_text_frame else []
            if sh.has_table:
                frames += [c.text_frame for row in sh.table.rows for c in row.cells]
            for tf in frames:
                for p in tf.paragraphs:
                    for r in p.runs:
                        if edit["old"] in r.text:
                            hits.append(r)
        if len(hits) != 1:
            raise UpdateError(f"slide {slide_no}: 'replace' text found {len(hits)} times "
                              f"(must be exactly once, inside one run): {edit['old'][:80]!r}")
        hits[0].text = hits[0].text.replace(edit["old"], edit["new"])
        if "italic" in edit:  # e.g. an estimate (italic) that is now a reported figure
            hits[0].font.italic = edit["italic"]
    elif op == "replace_shape":
        hits = deck_kit.shapes_with_text(slide, edit["contains"])
        if len(hits) != 1:
            raise UpdateError(f"slide {slide_no}: 'replace_shape' found {len(hits)} shapes "
                              f"containing {edit['contains'][:80]!r}")
        deck_kit.replace_text(hits[0], edit["text"])
    elif op == "notes_append":
        tf = slide.notes_slide.notes_text_frame
        tf.text = (tf.text.rstrip() + "\n\n" + edit["text"]).strip()
    elif op == "notes_replace":
        tf = slide.notes_slide.notes_text_frame
        if tf.text.count(edit["old"]) != 1:
            raise UpdateError(f"slide {slide_no}: notes text found {tf.text.count(edit['old'])} times: "
                              f"{edit['old'][:80]!r}")
        tf.text = tf.text.replace(edit["old"], edit["new"])
    else:
        raise UpdateError(f"unknown op {op!r}")


def build(market, changes_path, render=True):
    changes = json.loads(Path(changes_path).read_text(encoding="utf-8"))
    src, n = current_version(market)
    wd = work_dir(market, n + 1)
    prs = Presentation(src)
    changed = []
    for entry in changes.get("slides", []):
        no = entry["slide"]
        if not 1 <= no <= len(prs.slides):
            raise UpdateError(f"slide {no} does not exist (deck has {len(prs.slides)})")
        for e in entry["edits"]:
            _apply_edit(prs.slides[no - 1], e, no)
        changed.append(no)
    fonts = deck_kit.set_font_everywhere(prs, changes["font"]) if changes.get("font") else 0
    out = wd / "candidate.pptx"
    prs.save(out)
    n_slides, issues = check_deck.check(str(out))
    lines = [f"{x['level'].upper():7} {x['code']:9} {('slide ' + str(x['slide'])) if x['slide'] else 'deck':9} {x['msg']}"
             for x in issues]
    errors = [x for x in issues if x["level"] == "error"]
    lines.append(f"{len(errors)} errors, {len(issues) - len(errors)} warnings")
    (wd / "check.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copy(changes_path, wd / "changes.json") if Path(changes_path).resolve() != (wd / "changes.json").resolve() else None
    previews = []
    if render and changed:
        from render_previews import render as render_png
        previews = render_png(out, wd / "previews", sorted(set(changed)))
    return {"source": src.name, "candidate": str(out), "changed_slides": sorted(set(changed)),
            "fonts_switched": fonts, "errors": len(errors), "warnings": len(issues) - len(errors),
            "check": str(wd / "check.txt"), "previews": [str(p) for p in previews]}


# ---------------------------------------------------------------- update state, checker rounds
def ustate_path(wd):
    return wd / "state.json"


def load_ustate(wd):
    p = ustate_path(wd)
    if not p.exists():
        return {"checks": []}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise UpdateError(f"{p} cannot be read ({exc}); restore it by hand")


def save_ustate(wd, st):
    st["updated"] = datetime.now().isoformat(timespec="seconds")
    tmp = ustate_path(wd).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ustate_path(wd))


def check_round(market, findings):
    src, n = current_version(market)
    wd = work_dir(market, n + 1)
    cand = wd / "candidate.pptx"
    if not cand.exists():
        raise UpdateError("no candidate yet: build it first, then call the checker")
    st = load_ustate(wd)
    probs = fnd.verify(st["checks"], ROOT)
    if probs:
        raise UpdateError("findings files changed:\n  " + "\n  ".join(probs))
    k = len(st["checks"]) + 1
    if k > MAX_ROUNDS:
        raise UpdateError(f"{MAX_ROUNDS} checker rounds used; report to Michael")
    if k == 2 and st["checks"][0]["must_fix"] == 0:
        raise UpdateError("round 2 only follows a round 1 with must-fix findings; round 1 had none")
    sha = fnd.sha256(cand)
    if k == 2 and sha == st["checks"][0]["candidate_sha256"]:
        raise UpdateError("the candidate has not changed since round 1: fix the must-fix findings and build again")
    expected = wd / "checks" / f"deck.r{k}.md"
    if Path(findings).resolve() != expected.resolve():
        raise UpdateError(f"save the checker's output verbatim as {expected.relative_to(ROOT).as_posix()} "
                          f"(round {k}), then pass that file")
    try:
        r = fnd.read_round(expected, ROOT, "deck", market, k)
    except fnd.FindingsError as exc:
        raise UpdateError(str(exc))
    r["candidate_sha256"] = sha
    st["checks"].append(r)
    save_ustate(wd, st)
    return r


def from_build_init(market):
    """Copies the build's JSON to update_v<N+1>/base/ (as it was) and build/ (to edit)."""
    src, n = current_version(market)
    work = deck_dir(market) / "work"
    wd = work_dir(market, n + 1)
    missing = [x for x in BUILD_JSON if not (work / x).exists()]
    if missing:
        raise UpdateError(f"not a /build-deck deck: work/ has no {missing}")
    for sub in ("base", "build"):
        if (wd / sub).exists():
            raise UpdateError(f"{(wd / sub).relative_to(ROOT)} exists: the from-build update is already started")
    for sub in ("base", "build"):
        (wd / sub).mkdir(parents=True)
        for x in BUILD_JSON:
            if (work / x).is_dir():
                shutil.copytree(work / x, wd / sub / x, ignore=shutil.ignore_patterns("*.before*"))
            else:
                shutil.copy2(work / x, wd / sub / x)
    st = load_ustate(wd)
    st.update(mode="from-build", base_version=n, started=datetime.now().isoformat(timespec="seconds"))
    save_ustate(wd, st)
    return wd


def build_from_build(market, render=True):
    """The candidate regenerated from update_v<N+1>/build/ with build_deck's generators."""
    import build_deck as bd
    src, n = current_version(market)
    wd = work_dir(market, n + 1)
    bdir = wd / "build"
    if not bdir.exists():
        raise UpdateError("run from-build first")
    bd.ROOT = ROOT
    bd.WORK_OVERRIDE[market] = bdir
    try:
        plan = bd.load_plan(market)
        cfg = bd.load_cfg(market)
        errors = []
        bd.SOURCE_NOTES.clear()
        for c in plan["chapters"]:
            errors += [f"{c['key']}: {e}" for e in bd.validate_chapter(market, c, cfg)]
        st = json.loads((bdir / "storyline.json").read_text(encoding="utf-8"))
        errors += [f"storyline: {e}" for e in bd.storyline_errors(plan, st)]
        if errors:
            raise UpdateError("candidate not built:\n  " + "\n  ".join(errors))
        prs, pages = bd.compose(market, plan, st)
    finally:
        bd.WORK_OVERRIDE.pop(market, None)
    out = wd / "candidate.pptx"
    prs.save(out)
    n_slides, issues = check_deck.check(str(out))
    lines = [f"{x['level'].upper():7} {x['code']:9} {('slide ' + str(x['slide'])) if x['slide'] else 'deck':9} {x['msg']}"
             for x in issues]
    errs = [x for x in issues if x["level"] == "error"]
    lines.append(f"{len(errs)} errors, {len(issues) - len(errs)} warnings")
    (wd / "check.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    ust = load_ustate(wd)
    ust.update(mode="from-build", built=datetime.now().isoformat(timespec="seconds"), slides=n_slides,
               pages=pages, data_cutoff=plan.get("data_cutoff"))
    save_ustate(wd, ust)
    previews = []
    if render:
        from render_previews import render as render_png
        pdir = wd / "previews"
        if pdir.exists():
            shutil.rmtree(pdir)
        previews = render_png(out, pdir)
    return {"source": src.name, "candidate": str(out), "slides": n_slides, "errors": len(errs),
            "warnings": len(issues) - len(errs), "check": str(wd / "check.txt"),
            "source_notes": list(bd.SOURCE_NOTES), "previews": [str(p) for p in previews]}


def _slide_lines(path):
    """{(tracker, occurrence): [text lines]} with the notes as lines starting 'notes: '."""
    import dump_deck
    out, seen = {}, {}
    for s in dump_deck.dump(str(path))["slides"]:
        texts = [x["text"] for x in s["shapes"] if x["text"]]
        tracker = texts[0] if texts and s["slide"] > 1 else ("COVER" if s["slide"] == 1 else "?")
        if s["slide"] > 1 and re.fullmatch(r"\d+", tracker or ""):
            tracker = "?"
        seen[tracker] = seen.get(tracker, 0) + 1
        out[(tracker, seen[tracker])] = {"slide": s["slide"], "lines": [t for t in texts if not re.fullmatch(r"\d+", t)]
                                         + [f"notes: {ln}" for ln in s["notes"].splitlines() if ln.strip()]}
    return out


def text_diff(market):
    """Every slide-text change between vN and the candidate, tied to a finding or not."""
    import difflib
    src, n = current_version(market)
    wd = work_dir(market, n + 1)
    cand = wd / "candidate.pptx"
    if not cand.exists():
        raise UpdateError("no candidate yet")
    cmap_p = wd / "change_map.json"
    cmap = json.loads(cmap_p.read_text(encoding="utf-8")) if cmap_p.exists() else []
    old, new = _slide_lines(src), _slide_lines(cand)

    def tie(tracker, line):
        for m in cmap:
            if tracker.lower().startswith(str(m.get("tracker", "")).lower()) and \
                    (m.get("contains") == "*" or str(m.get("contains", "\0")) in line):
                return str(m.get("finding"))
        return None
    rows, untied = [], 0
    keys = sorted(set(old) | set(new), key=lambda k_: (new.get(k_) or old.get(k_))["slide"])
    for key in keys:
        a = (old.get(key) or {"lines": []})["lines"]
        b = (new.get(key) or {"lines": []})["lines"]
        if a == b:
            continue
        where = f"{key[0]}{' #' + str(key[1]) if key[1] > 1 else ''} (v{n} slide {(old.get(key) or {}).get('slide', '-')}, " \
                f"candidate slide {(new.get(key) or {}).get('slide', '-')})"
        rows.append(f"## {where}")
        for d in difflib.ndiff(a, b):
            if d[:2] in ("- ", "+ "):
                f = tie(key[0], d[2:])
                untied += f is None
                rows.append(f"- {'REMOVED' if d[0] == '-' else 'ADDED  '} [{('finding ' + f) if f else 'UNTIED: needs Michael'}] "
                            f"{d[2:][:400]}")
        rows.append("")
    head = [f"# Text diff: v{n} ({src.name}) -> candidate", "",
            f"Changed lines: {sum(1 for r in rows if r.startswith('- '))}; untied (need Michael's approval): {untied}", ""]
    (wd / "text_diff.md").write_text("\n".join(head + rows) + "\n", encoding="utf-8")
    return wd / "text_diff.md", untied, sum(1 for r in rows if r.startswith("- "))


# ---------------------------------------------------------------- publish
def publish(market, title_month=None, accept_open=False, accept_changed=False):
    src, n = current_version(market)
    wd = deck_dir(market) / "work" / f"update_v{n + 1}"
    cand = wd / "candidate.pptx"
    if not cand.exists():
        raise UpdateError(f"no candidate at {cand}; run build first")
    ust = load_ustate(wd)
    if not ust["checks"]:
        raise UpdateError("no checker round recorded for this candidate (call the checker, then check-round)")
    probs = fnd.verify(ust["checks"], ROOT)
    if probs:
        raise UpdateError("findings files changed:\n  " + "\n  ".join(probs))
    last = ust["checks"][-1]
    if accept_open and last["round"] < MAX_ROUNDS:
        raise UpdateError(f"--accept-open is allowed only after round {MAX_ROUNDS}")
    if last["must_fix"]:
        if last["round"] < MAX_ROUNDS:
            raise UpdateError(f"round {last['round']} has {last['must_fix']} must-fix findings: fix them, build again, "
                              f"checker round {last['round'] + 1}")
        if not accept_open:
            raise UpdateError(f"round {MAX_ROUNDS} still has {last['must_fix']} must-fix findings: fix them, or Michael "
                              f"decides to publish with --accept-open")
    changed_after = fnd.sha256(cand) != last["candidate_sha256"]
    if changed_after and not accept_changed:
        raise UpdateError(f"the candidate changed after checker round {last['round']} (rebuilt since): run another "
                          f"checker round if the rules allow it, or Michael publishes it with --accept-changed")
    from_build = ust.get("mode") == "from-build"
    changes = json.loads((wd / "changes.json").read_text(encoding="utf-8")) if (wd / "changes.json").exists() else {}
    name = VERSION_RE.sub(f"(v{n + 1}).pptx", src.name)
    if title_month:
        name = re.sub(r", [A-Z][a-z]+ \d{4} \(", f", {title_month} (", name)
    archive = deck_dir(market) / "archive"
    archive.mkdir(exist_ok=True)
    if (archive / src.name).exists():
        raise UpdateError(f"{src.name} is already in archive/; not overwriting")
    shutil.move(str(src), str(archive / src.name))
    shutil.copy(cand, deck_dir(market) / name)
    log_path, log = versions_log(market)
    if not any(e.get("version") == n for e in log):
        log.append({"version": n, "file": src.name, "date": date.fromtimestamp(
            (archive / src.name).stat().st_mtime).isoformat(), "note": "recorded at publish of v%d" % (n + 1)})
    entry = {"version": n + 1, "file": name, "date": date.today().isoformat(),
             "published": datetime.now().isoformat(timespec="seconds"),
             "data_cutoff": changes.get("data_cutoff") or ust.get("data_cutoff"), "from": src.name,
             "changed_slides": sorted({s["slide"] for s in changes.get("slides", [])}),
             "font": changes.get("font"), "checker": [c["summary"] for c in ust["checks"]],
             "changed_after_last_check": changed_after}
    if from_build:
        entry.update(mode="from-build", changed_slides="all regenerated (see text_diff.md)")
    if last["must_fix"]:
        entry["unresolved_must_fix"] = last["must_fix"]
    log.append(entry)
    log_path.write_text(json.dumps(log, indent=2), encoding="utf-8")
    if from_build:  # the edited JSON becomes the deck's build JSON (v<N> JSON stays in update_v<N+1>/base/)
        work = deck_dir(market) / "work"
        for x in BUILD_JSON:
            if (work / x).is_dir():
                shutil.rmtree(work / x)
                shutil.copytree(wd / "build" / x, work / x)
            else:
                shutil.copy2(wd / "build" / x, work / x)
        bs = work / "build_state.json"
        if bs.exists():
            state = json.loads(bs.read_text(encoding="utf-8"))
            state["deck"].update(file=name, version=n + 1, published=entry["published"])
            bs.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"archived": str(archive / src.name), "new": str(deck_dir(market) / name)}


# ---------------------------------------------------------------- restyle (no content change)
def restyle(market, spec_path, render=True):
    """A look-only pass on the CURRENT version (no new version number): a colour map and
    italic fixes. Writes work/restyle_v<N>/candidate.pptx, the check, and before/after
    previews of every affected slide (plus side-by-side images)."""
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    src, n = current_version(market)
    wd = deck_dir(market) / "work" / f"restyle_v{n}"
    wd.mkdir(parents=True, exist_ok=True)
    prs = Presentation(src)
    colours = {k.upper() for k in spec.get("colours", {})}
    affected = set()
    for i, slide in enumerate(prs.slides, 1):
        roots = [slide._element] + [sh.chart._chartSpace for sh in slide.shapes if sh.has_chart]
        if any(el.get("val", "").upper() in colours for r in roots
               for el in r.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}srgbClr")):
            affected.add(i)
    counts = deck_kit.recolour(prs, spec.get("colours", {}))
    for e in spec.get("italic", []):
        try:
            deck_kit.italicise_part(prs.slides[e["slide"] - 1], e["text"], e.get("within"))
        except ValueError as exc:
            raise UpdateError(f"slide {e['slide']}: {exc}")
        affected.add(e["slide"])
    out = wd / "candidate.pptx"
    prs.save(out)
    shutil.copy(spec_path, wd / "restyle.json") if Path(spec_path).resolve() != (wd / "restyle.json").resolve() else None
    n_slides, issues = check_deck.check(str(out))
    errors = [x for x in issues if x["level"] == "error"]
    lines = [f"{x['level'].upper():7} {x['code']:9} {('slide ' + str(x['slide'])) if x['slide'] else 'deck':9} {x['msg']}"
             for x in issues] + [f"{len(errors)} errors, {len(issues) - len(errors)} warnings"]
    (wd / "check.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    compare = []
    if render and affected:
        from PIL import Image, ImageDraw
        from render_previews import render as render_png
        before = render_png(src, wd / "before", sorted(affected))
        after = render_png(out, wd / "after", sorted(affected))
        for b, a in zip(before, after):
            ib, ia = Image.open(b), Image.open(a)
            img = Image.new("RGB", (ib.width * 2 + 20, ib.height + 30), "white")
            d = ImageDraw.Draw(img)
            d.text((10, 8), f"BEFORE  {b.stem}", fill="black")
            d.text((ib.width + 30, 8), f"AFTER  {a.stem}", fill="black")
            img.paste(ib, (0, 30))
            img.paste(ia, (ib.width + 20, 30))
            path = wd / f"compare_{b.stem}.png"
            img.save(path)
            compare.append(str(path))
    return {"source": src.name, "candidate": str(out), "affected_slides": sorted(affected),
            "replacements": counts, "errors": len(errors), "warnings": len(issues) - len(errors),
            "check": str(wd / "check.txt"), "compare": compare}


def restyle_publish(market, note):
    """Replaces the current version with the restyle candidate after a backup to archive/."""
    src, n = current_version(market)
    wd = deck_dir(market) / "work" / f"restyle_v{n}"
    cand = wd / "candidate.pptx"
    if not cand.exists():
        raise UpdateError(f"no restyle candidate at {cand}; run restyle first")
    archive = deck_dir(market) / "archive"
    archive.mkdir(exist_ok=True)
    backup = archive / f"{src.stem} before restyle {date.today().isoformat()}.pptx"
    if backup.exists():
        raise UpdateError(f"{backup.name} already exists; not overwriting")
    shutil.copy2(src, backup)
    shutil.copy(cand, src)
    spec = json.loads((wd / "restyle.json").read_text(encoding="utf-8"))
    log_path, log = versions_log(market)
    log.append({"version": n, "file": src.name, "date": date.today().isoformat(),
                "pass": note, "published": datetime.now().isoformat(timespec="seconds"),
                "backup": f"archive/{backup.name}", "colours": spec.get("colours", {}),
                "italic": spec.get("italic", []), "content_changed": False})
    log_path.write_text(json.dumps(log, indent=2), encoding="utf-8")
    return {"backup": str(backup), "replaced": str(src)}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Deck update tools.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("status", "show", "impact", "build", "publish", "restyle", "restyle-publish",
                 "from-build", "text-diff", "check-round"):
        sp = sub.add_parser(name)
        sp.add_argument("--market", required=True)
        if name == "show":
            sp.add_argument("--slides", required=True, help="e.g. 6,12")
        if name == "impact":
            sp.add_argument("--since", help="YYYY-MM-DD (default: date of the current version)")
        if name == "build":
            sp.add_argument("--changes", help="text edits (changes.json)")
            sp.add_argument("--from-build", action="store_true", help="regenerate from update_v<N+1>/build/")
            sp.add_argument("--no-render", action="store_true")
        if name == "check-round":
            sp.add_argument("--findings", required=True, help="the checker's output, saved verbatim")
        if name == "restyle":
            sp.add_argument("--spec", required=True, help="restyle.json: colours map and italic fixes")
        if name == "restyle-publish":
            sp.add_argument("--note", required=True, help='e.g. "colour pass: palette colours only"')
        if name == "publish":
            sp.add_argument("--title-month", help='e.g. "December 2026" for the file name')
            sp.add_argument("--accept-open", action="store_true",
                            help=f"publish with must-fix findings open (only after round {MAX_ROUNDS}, Michael's decision)")
            sp.add_argument("--accept-changed", action="store_true",
                            help="publish a candidate changed after its last checker round (Michael's decision)")
    args = ap.parse_args()
    refusal, warning = build_state_check(args.market)
    if warning:
        print(f"WARNING: {warning}")
    if refusal:
        print(f"{'NOTE' if args.cmd == 'status' else 'ERROR'}: {refusal}")
        if args.cmd != "status":
            return 1
    try:
        if args.cmd == "status":
            print(json.dumps(version_info(args.market), indent=1))
        elif args.cmd == "show":
            src, _ = current_version(args.market)
            prs = Presentation(src)
            for no in (int(x) for x in args.slides.split(",")):
                sl = prs.slides[no - 1]
                print(f"===== slide {no}")
                for sh in sl.shapes:
                    if sh.has_text_frame and sh.text_frame.text.strip():
                        print("  |", sh.text_frame.text.replace("\n", " / "))
                    if sh.has_table:
                        for row in sh.table.rows:
                            print("  #", " | ".join(c.text.replace("\n", " ") for c in row.cells))
                print("  NOTES:", sl.notes_slide.notes_text_frame.text if sl.has_notes_slide else "")
        elif args.cmd == "impact":
            info, since, items = impact(args.market, args.since)
            wd = work_dir(args.market, info["version"] + 1)
            (wd / "impact.json").write_text(json.dumps({"version": info, "since": since, "items": items},
                                                       indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"Current: {info['file']} (v{info['version']}, {info['date']}, data to {info['data_cutoff']})")
            print(f"Deck impact items in digests after {since}: {len(items)}")
            for it in sorted(items, key=lambda x: (x["slide"] or 999, x["digest"])):
                print(f"  p.{it['slide']} [{it['digest']}] {it['text'][:150]}")
            print(f"Saved {wd / 'impact.json'}")
        elif args.cmd == "build":
            if args.from_build == bool(args.changes):
                raise UpdateError("give either --changes <changes.json> or --from-build")
            res = build_from_build(args.market, render=not args.no_render) if args.from_build else \
                build(args.market, args.changes, render=not args.no_render)
            print(json.dumps(res, indent=1))
        elif args.cmd == "from-build":
            print(f"Started: {from_build_init(args.market)} (edit build/, keep base/ as it is)")
        elif args.cmd == "text-diff":
            path, untied, total = text_diff(args.market)
            print(f"{total} changed lines, {untied} not tied to a finding (Michael approves each): {path}")
        elif args.cmd == "check-round":
            r = check_round(args.market, args.findings)
            print(f"Round {r['round']} recorded ({r['file']}, sha256 {r['sha256'][:12]}; candidate "
                  f"{r['candidate_sha256'][:12]}): {r['summary']}")
        elif args.cmd == "restyle":
            print(json.dumps(restyle(args.market, args.spec), indent=1))
        elif args.cmd == "restyle-publish":
            print(json.dumps(restyle_publish(args.market, args.note), indent=1))
        elif args.cmd == "publish":
            print(json.dumps(publish(args.market, args.title_month, args.accept_open, args.accept_changed), indent=1))
    except UpdateError as exc:
        print(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
