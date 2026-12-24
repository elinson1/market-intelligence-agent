"""
build_deck.py - the mechanical steps of /build-deck (.claude/commands/build-deck.md).

Claude researches each chapter and writes two files in markets/<id>/deck/work/:
  facts/<chapter>.json   the fact base: only facts from pages Claude opened, each with
                         source_file (a saved copy in work/sources/, see save_source.py),
                         page and the exact quote it relies on
  slides/<chapter>.json  the chapter's slides, built from those facts
This script checks them, builds the slides with deck_kit (native charts, Aptos, 12pt
minimum, palette only), renders previews and runs check_deck.py. work/plan.json holds
the plan (chapters, title, date); progress is in work/build_state.json, so a later
session resumes at the first unfinished chapter and its step.

Each chapter goes pending -> built -> checked (checker round 1) [-> fixed -> checked
(round 2)] -> done. Round 2 only follows a round 1 with must-fix findings; a chapter
closes with open must-fix findings only after round 2, with --accept-open. The deck
goes pending -> assembled -> checked [-> fixed -> checked] -> done, by the same rules,
and stays a draft until Michael approves and `publish` runs.

  init        py scripts/deck/build_deck.py init --market <id> --title "The renewable energy market"
                  --date "January 2027" [--chapters definition,size,players]
  status      py scripts/deck/build_deck.py status --market <id>    (progress, where to resume, and
              a warning if a scheduled digest runs within 2 hours: shared usage limit)
  migrate     py scripts/deck/build_deck.py migrate --market <id> [--write]
              a build made before build_state.json: prints the state it would create from
              plan.json; --write saves it (plan.json is not changed)
  check-facts py scripts/deck/build_deck.py check-facts --market <id> --chapter size
              also checks each fact's saved copy: listed in sources.json, SHA-256 unchanged,
              the page exists, the quote is on it (required in builds started from now on:
              plan.json "sources_required")
  build       py scripts/deck/build_deck.py build --market <id> --chapter size
              checks facts and slides (every number on a slide traces to a fact), builds the
              draft deck (cover + all built chapters), previews this chapter, check_deck.py
  check-round py scripts/deck/build_deck.py check-round --market <id> --chapter size
                  --findings markets/<id>/deck/work/checks/size.r1.md
              records a checker round: the file's SHA-256 and the checker's Summary line
  chapter-done py scripts/deck/build_deck.py chapter-done --market <id> --chapter size [--accept-open]
              closes the chapter (refused if the build is stale, a findings file changed, or
              must-fix findings are open; --accept-open only after round 2)
  storyline   py scripts/deck/build_deck.py storyline --market <id> [--approve]
              checks work/storyline.json; --approve marks it final for assembly
  assemble    py scripts/deck/build_deck.py assemble --market <id>
              cover + executive summary + chapters + appendix -> deck/<name> (v1).pptx,
              versions.json v1 with status "draft", check_deck.py, previews of every slide.
              Run again after deck fixes: it replaces the draft (never a published file)
  deck-check  py scripts/deck/build_deck.py deck-check --market <id> --findings markets/<id>/deck/work/checks/deck.r1.md
  deck-done   py scripts/deck/build_deck.py deck-done --market <id> [--accept-open]
  key-facts   py scripts/deck/build_deck.py key-facts --market <id>
              writes work/deck-key-facts.proposed.md from the fact base (show it before saving)
  report      py scripts/deck/build_deck.py report --market <id>
              the data for the final report: unresolved must-fix, the checker's Summary line
              for every round, findings-file integrity, weak data, gaps, domains that prompted
  publish     py scripts/deck/build_deck.py publish --market <id> [--accept-unresolved]
              only after Michael approves the deck: versions.json status "published", and
              work/deck-key-facts.proposed.md copied to deck/deck-key-facts.md

Chapter order and slide counts follow specs/Market Report Deck Spec.docx.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.parse as up
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import deck_kit as k  # noqa: E402
import check_deck  # noqa: E402
import findings as fnd  # noqa: E402  (scripts/findings.py)
import source_kit as sk  # noqa: E402

ROOT = HERE.parent.parent
CHAPTERS = [  # key, tracker name, slides in the spec (base)
    ("definition", "Market definition and scope", 1),
    ("size", "Market size and growth", 2),
    ("segments", "Segments and products", 2),
    ("value_chain", "Value chain", 1),
    ("players", "Key players and market share", 3),
    ("trends", "Trends and growth drivers", 2),
    ("technology", "Technology and innovation", 1),
    ("regulation", "Regulation", 1),
    ("risks", "Risks", 1),
    ("implications", "Implications and opportunities", 2),
]
STATE_FILE = "build_state.json"
CH_STEPS = ("pending", "built", "checked", "fixed", "done")
DECK_STEPS = ("pending", "assembled", "checked", "fixed", "done")
MAX_ROUNDS = 2      # checker rounds per chapter (and for the whole deck)
FACT_FIELDS = ("id", "claim", "value", "source", "url", "opened", "opened_on", "tier", "reliability")
TIERS = ("official", "company", "international", "press", "law_firm_rating", "other")
APPENDIX_ROWS = 11
DIGEST_WARN_HOURS = 2


class BuildError(Exception):
    pass


# ---------------------------------------------------------------- paths and plan
def mdir(market):
    return ROOT / "markets" / market


WORK_OVERRIDE = {}  # market -> folder: update_deck.py --from-build reads facts/slides/storyline there


def wdir(market):
    d = WORK_OVERRIDE.get(market) or (mdir(market) / "deck" / "work")
    d.mkdir(parents=True, exist_ok=True)
    return d


def sources_dir(market):
    """Saved source copies live in the build's own work folder, also when an update
    reads its facts from another folder."""
    return sk.sources_dir(ROOT, market)


def load_cfg(market):
    import collect_news
    old = collect_news.ROOT
    collect_news.ROOT = ROOT
    try:
        return collect_news.load_config(market)
    finally:
        collect_news.ROOT = old


def plan_path(market):
    return wdir(market) / "plan.json"


def load_plan(market):
    p = plan_path(market)
    if not p.exists():
        raise BuildError(f"no plan for '{market}'; run init first")
    return json.loads(p.read_text(encoding="utf-8"))


def save_plan(market, plan):
    plan["updated"] = datetime.now().isoformat(timespec="seconds")
    plan_path(market).write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")


def init(market, title, date_text, chapters=None):
    cfg = load_cfg(market)
    if cfg.get("setup_status") == "draft":
        raise BuildError(f"markets/{market}/config.yaml is still a draft (setup_status: draft); "
                         f"build the deck after Michael approves the market set-up")
    p = plan_path(market)
    if p.exists():
        raise BuildError(f"{p.relative_to(ROOT)} exists: a build is in progress; use status to resume")
    keys = chapters or [c[0] for c in CHAPTERS]
    known = {c[0]: c for c in CHAPTERS}
    bad = [c for c in keys if c not in known]
    if bad:
        raise BuildError(f"unknown chapters {bad}; known: {', '.join(known)}")
    plan = {"market": market, "market_name": cfg.get("market_name", market), "title": title, "date": date_text,
            "created": datetime.now().isoformat(timespec="seconds"), "data_cutoff": None,
            "chapters": [{"key": c, "name": known[c][1], "spec_slides": known[c][2]} for c in keys],
            "storyline": "pending", "assembled": None, "sources_required": True}
    for sub in ("facts", "slides", "previews", "checks"):
        (wdir(market) / sub).mkdir(exist_ok=True)
    save_plan(market, plan)
    save_state(market, new_state(plan))
    return plan


def chapter(plan, key):
    for c in plan["chapters"]:
        if c["key"] == key:
            return c
    raise BuildError(f"chapter '{key}' is not in this plan")


def awaiting_michael(rec):
    """Round 2 is recorded and still has must-fix findings: only Michael can close it
    (fix and he decides, or he has it closed with --accept-open)."""
    return rec["step"] in ("checked", "fixed") and rec["checks"] and rec["checks"][-1]["must_fix"] \
        and rec["checks"][-1]["round"] >= MAX_ROUNDS


def next_step(plan, st):
    """Where to resume: the first chapter that is not done, at its step (chapters awaiting
    Michael are skipped), then the deck."""
    waiting = [c["key"] for c in plan["chapters"] if awaiting_michael(st["chapters"][c["key"]])]
    for c in plan["chapters"]:
        rec = st["chapters"][c["key"]]
        if rec["step"] == "done" or c["key"] in waiting:
            continue
        n = len(rec["checks"])
        step = {"pending": "research, write facts/{0}.json and slides/{0}.json, then build",
                "built": f"call the checker (round {n + 1}), save its output as checks/{{0}}.r{n + 1}.md, "
                         f"then check-round",
                "checked": "fix the findings and build again" + (
                    f", then checker round {n + 1}" if rec["checks"] and rec["checks"][-1]["must_fix"]
                    and n < MAX_ROUNDS else ", then chapter-done"),
                "fixed": (f"call the checker (round {n + 1}), then check-round"
                          if rec["checks"] and rec["checks"][-1]["must_fix"] and n < MAX_ROUNDS
                          else "chapter-done")}[rec["step"]].format(c["key"])
        note = f" (awaiting Michael: {', '.join(waiting)})" if waiting else ""
        return f"chapter '{c['key']}' ({c['name']}), step '{rec['step']}': {step}{note}"
    if waiting:
        return (f"stop and report: chapters awaiting Michael's decision on open must-fix findings after round "
                f"{MAX_ROUNDS}: {', '.join(waiting)} (storyline and assembly wait for them)")
    d = st["deck"]
    if d["step"] == "pending":
        if plan["storyline"] != "approved":
            return "storyline pass: write work/storyline.json, check it, then storyline --approve"
        return "assemble the deck (cover, executive summary, chapters, appendix)"
    if awaiting_michael(d):
        return f"stop and report: the whole-deck check still has must-fix findings after round {MAX_ROUNDS}"
    if d["step"] != "done":
        n = len(d["checks"])
        return {"assembled": f"whole-deck check: checker round {n + 1} (mode deck), then deck-check",
                "checked": "fix the findings (chapters, storyline), build the changed chapters, assemble again",
                "fixed": (f"whole-deck checker round {n + 1}, then deck-check"
                          if d["checks"] and d["checks"][-1]["must_fix"] and n < MAX_ROUNDS
                          else "deck-done")}[d["step"]]
    if d.get("published"):
        return "published"
    return "deck done (draft): key-facts, report, and the ONE report to Michael; publish only after his OK"


# ---------------------------------------------------------------- digest warning (shared usage)
def scheduled_digest_runs():
    """Next run times of the scheduled weekly digest tasks, from Task Scheduler."""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-ScheduledTask -TaskPath '\\MarketAgent\\' -ErrorAction SilentlyContinue | "
                            "Where-Object { $_.TaskName -like '*weekly digest' } | ForEach-Object { "
                            "$i = $_ | Get-ScheduledTaskInfo; $_.TaskName + '|' + "
                            "$i.NextRunTime.ToString('yyyy-MM-ddTHH:mm:ss') }"],
                           capture_output=True, text=True, timeout=60)
        out = []
        for line in r.stdout.splitlines():
            if "|" in line:
                name, t = line.strip().split("|", 1)
                out.append((name, datetime.fromisoformat(t)))
        return out
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []


def digest_warning(now=None, runs=None, lock=None):
    now = now or datetime.now()
    runs = scheduled_digest_runs() if runs is None else runs
    lock = (ROOT / "markets" / "claude_run.lock") if lock is None else lock
    msgs = []
    for name, t in runs:
        if now - timedelta(hours=DIGEST_WARN_HOURS) <= t <= now + timedelta(hours=DIGEST_WARN_HOURS):
            msgs.append(f"'{name}' is scheduled at {t:%a %d %b %H:%M}, within {DIGEST_WARN_HOURS} hours: "
                        f"this session and the digest share the Claude usage limit")
    if Path(lock).exists():
        msgs.append("a digest run is in progress right now (markets/claude_run.lock)")
    return msgs


# ---------------------------------------------------------------- facts
def allowed_domains(cfg):
    out = set()
    for ds in (cfg.get("source_domains") or {}).values():
        out |= {d.lower() for d in ds}
    out |= {x["domain"].lower() for x in cfg.get("deck_sources") or []}
    return {d[4:] if d.startswith("www.") else d for d in out}


def domain_ok(url, allowed):
    host = (up.urlsplit(url).hostname or "").lower()  # the host name: no port, no user part
    host = host[4:] if host.startswith("www.") else host
    return any(host == d or host.endswith("." + d) for d in allowed)


def load_facts(market, key):
    p = wdir(market) / "facts" / f"{key}.json"
    if not p.exists():
        raise BuildError(f"no fact base {p.relative_to(ROOT)}")
    return json.loads(p.read_text(encoding="utf-8"))


def check_facts(market, key, cfg=None):
    cfg = cfg or load_cfg(market)
    fb = load_facts(market, key)
    allowed = allowed_domains(cfg)
    required = bool(load_plan(market).get("sources_required"))
    errors = []
    ids = set()
    facts = fb.get("facts", [])
    for f in facts:
        fid = f.get("id", "?")
        if fid in ids:
            errors.append(f"{fid}: duplicate id")
        ids.add(fid)
        if f.get("estimate"):
            for fld in ("id", "claim", "value", "method", "confidence", "based_on"):
                if not f.get(fld):
                    errors.append(f"{fid}: estimate needs '{fld}'")
            continue
        for fld in FACT_FIELDS:
            if f.get(fld) in (None, ""):
                errors.append(f"{fid}: missing '{fld}'")
        if f.get("opened") is not True:
            errors.append(f"{fid}: only facts from pages actually opened (opened: true) can go in")
        if f.get("tier") and f["tier"] not in TIERS:
            errors.append(f"{fid}: tier must be one of {TIERS}")
        if f.get("reliability") and f["reliability"] not in ("high", "medium", "low"):
            errors.append(f"{fid}: reliability must be high, medium or low")
        if f.get("url") and not domain_ok(f["url"], allowed):
            errors.append(f"{fid}: {up.urlsplit(f['url']).netloc} is not a source in the config "
                          f"(source_domains or deck_sources); propose adding it, never use it unapproved")
        errors += source_errors(market, f, required=required)
    for f in facts:
        for b in f.get("based_on") or []:
            if b not in ids:
                errors.append(f"{f.get('id')}: based_on '{b}' is not in this fact base")
    return facts, errors


_SRC_OK = {}  # (file, sha) -> problem or None, per run
SOURCE_NOTES = []  # quotes that matched only after the number/unit swap (shown by check-facts and build)


def source_errors(market, f, required=False):
    """The fact's saved copy: listed, SHA-256 unchanged, page exists, quote on the page."""
    fid = f.get("id", "?")
    if not f.get("source_file"):
        return [f"{fid}: needs source_file, page and quote (the saved copy it relies on)"] if required else []
    sdir = sources_dir(market)
    try:
        name, e = sk.entry_for(sdir, f["source_file"])
    except sk.SourceError as exc:
        return [f"{fid}: {exc}"]
    key = (name, e["sha256"])
    if key not in _SRC_OK:
        _SRC_OK[key] = sk.verify_entry(sdir, name, e)
    if _SRC_OK[key]:
        return [f"{fid}: {_SRC_OK[key]}"]
    if not str(f.get("quote") or "").strip():
        return [f"{fid}: needs the exact quote(s) it relies on from {name}"]
    page = f.get("page")
    if e["kind"] == "pdf" and not page:
        return [f"{fid}: {name} is a PDF: give the page (counted as the PDF counts, from 1)"]
    try:
        text = sk.page_text(sdir / name, page if e["kind"] == "pdf" else None)
    except sk.SourceError as exc:
        return [f"{fid}: {exc}"]
    quotes = f["quote"] if isinstance(f["quote"], list) else [f["quote"]]
    out = []
    where = f"{name}{f' p.{page}' if page else ''}"
    for q in quotes:
        kind = sk.match_kind(text, q)
        if kind is None:
            ratio, line = sk.closest_line(text, q)
            out.append(f"{fid}: quote not found on {where}: '{q[:80]}'. "
                       f"Closest line ({ratio:.0%} alike): {line[:160]}")
        elif kind == sk.AFTER_SWAP:
            note = (f"{fid}: quote matched after swap on {where}: '{q[:80]}' (a number and its unit were put "
                    f"back in reading order; the checker looks at this page itself)")
            if note not in SOURCE_NOTES:
                SOURCE_NOTES.append(note)
    return out


# ---------------------------------------------------------------- number tracing
NUM_RE = re.compile(r"(?<![A-Za-z\d.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\d])")


def numbers_in(text):
    """Numbers a reader sees, without years (1900-2100), small counts (<= 12), page links
    ("p. 4") and labels glued to letters (Q2, H1, CO2)."""
    out = []
    for m in NUM_RE.finditer(text):
        start = m.start()
        before = text[max(0, start - 5):start]
        if re.search(r"p\.\s*$", before):
            continue
        # short years: "2021-25", "Jun-26", "'25"
        if len(m.group(0)) == 2 and re.search(r"((19|20)\d\d[-–]|[A-Z][a-z]{2}[-\s]|')$", before):
            continue
        whole, dec = m.group(1).replace(",", ""), m.group(2) or ""
        n = float(whole + dec)
        if not dec and (1900 <= n <= 2100 or n <= 12):
            continue
        out.append((m.group(0), n, len(dec) - 1 if dec else 0))
    return out


def fact_numbers(facts, derived):
    vals = []
    for f in facts:
        v = f.get("value")
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, (int, float)):
                vals.append(float(x))
            elif isinstance(x, str):
                vals += [n for _, n, _ in numbers_in(x)]
        vals += [n for _, n, _ in numbers_in(str(f.get("claim", "")))]
    for d in derived or []:
        vals.append(float(d["value"]))
    return vals


def traced(n, decimals, vals):
    """True if n is a fact value (or B/M/T or % rescaling of one) shown to `decimals`
    places, rounding half up (22.5 shown as 23)."""
    tol = 0.5 * 10 ** -decimals + 1e-9
    for v in vals:
        for scale in (1, 1e-3, 1e3, 1e-6, 1e6, 1e-9, 1e9, 100, 0.01):
            if abs(v * scale - n) <= tol:
                return True
    return False


def slide_strings(spec):
    skip = {"notes", "sources", "tracker", "facts", "derived", "type", "watch_for", "number_format", "colour",
            "kind", "highlight", "col_widths", "row_h", "cols"}
    out = []

    def walk(x, key=None):
        if key in skip:
            return
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, (int, float)) and not isinstance(x, bool) and key not in ("from", "to", "cols"):
            out.append(f"{x}")
        elif isinstance(x, list):
            for y in x:
                walk(y, key)
        elif isinstance(x, dict):
            for kk, v in x.items():
                walk(v, kk)
    walk(spec)
    return out


def untraced_numbers(spec, facts_by_id):
    ids = spec.get("facts") or []
    missing = [i for i in ids if i not in facts_by_id]
    used = [facts_by_id[i] for i in ids if i in facts_by_id]
    vals = fact_numbers(used, spec.get("derived"))
    bad = []
    for s in slide_strings(spec):
        for shown, n, dec in numbers_in(s):
            if not traced(n, dec, vals):
                bad.append(shown)
    return missing, sorted(set(bad), key=bad.index)


# ---------------------------------------------------------------- slides
def load_slides(market, key):
    p = wdir(market) / "slides" / f"{key}.json"
    if not p.exists():
        raise BuildError(f"no slide file {p.relative_to(ROOT)}")
    return json.loads(p.read_text(encoding="utf-8"))


def two_charts(s, spec):
    """Two charts side by side that support one message (design rule 6): a dashed line
    between them, tops aligned, both title blocks two lines (chart_title pads them).
    spec["left"] / spec["right"]: {"chart": "column" | "bar", "chart_title": [line 1, line 2],
    then the chart's own fields: column = bars, cagr, number_format, legend, legend_note;
    bar = categories, series, number_format, highlight}."""
    gap = 0.5
    pw = (k.BODY_RIGHT - k.LEFT - gap) / 2
    top, bottom = k.BODY_TOP, 5.72
    k.vline(s, k.LEFT + pw + gap / 2, top, bottom - top, color="grey", width=1.0, dash=True)
    for i, side in enumerate(("left", "right")):
        p = spec[side]
        x = k.LEFT + i * (pw + gap)
        y = k.chart_title(s, x, top + 0.03, pw, *p["chart_title"])
        if p["chart"] == "column":
            if p.get("legend", True):
                k.legend(s, x, y - 0.02, [("Actual", "teal", False, False), ("Est.", "blue4", True, True)]
                         + ([(p["legend_note"], None, False, False)] if p.get("legend_note") else []))
            gf, centres, bw = k.column_chart(s, x, y + 0.58, pw, bottom - (y + 0.58), p["bars"],
                                             p.get("number_format", "#,##0"))
            k.cagr_arrows(s, y + 0.3, centres, bw, p.get("cagr", []))
        elif p["chart"] == "bar":
            k.bar_chart(s, x, y, pw, bottom - y, p["categories"], p["series"],
                        p.get("number_format", "0.0"), p.get("highlight"), by_size=p.get("colour_by_size", False))
        else:
            raise BuildError(f"two_charts: unknown chart '{p['chart']}' ({side})")


def build_slide(prs, spec, number):
    t = spec["type"]
    s = k.content_slide(prs, spec, number)
    body_w = k.BODY_RIGHT - k.LEFT
    y = k.BODY_TOP
    if spec.get("chart_title"):
        y = k.chart_title(s, k.LEFT, y + 0.03, body_w + 0.2, *spec["chart_title"])
    if t == "text_columns":
        k.text_columns(s, spec["columns"], **({"bottom": 5.75} if spec.get("footnote") else {}))  # above the footnote
    elif t == "column_chart":
        if spec.get("legend", True):
            k.legend(s, k.LEFT, y - 0.02, [("Actual", "teal", False, False), ("Estimate", "blue4", True, True)]
                     + ([(spec["legend_note"], None, False, False)] if spec.get("legend_note") else []))
        gf, centres, bw = k.column_chart(s, k.LEFT, y + 0.58, body_w - 0.6, 5.72 - (y + 0.58), spec["bars"],
                                         spec.get("number_format", "#,##0"))
        k.cagr_arrows(s, y + 0.3, centres, bw, spec.get("cagr", []))
    elif t == "bar_chart":
        k.bar_chart(s, k.LEFT, y, body_w, 5.72 - y, spec["categories"], spec["series"],
                    spec.get("number_format", "0.0"), spec.get("highlight"),
                    by_size=spec.get("colour_by_size", False))
    elif t == "doughnut":
        size = min(5.72 - y, 3.6)
        k.doughnut(s, k.LEFT, y, size, spec["slices"], spec["centre_value"], spec["centre_label"])
        if spec.get("table"):
            tb = spec["table"]
            k.table(s, k.LEFT + size + 0.3, y + 0.1, body_w - size - 0.3, tb["header"], tb["rows"],
                    tb.get("col_widths"))
    elif t == "table":
        row_h = spec.get("row_h", 0.4)
        h = row_h * (len(spec["rows"]) + 1)
        yt = y + max(0.05, (5.72 - y - h) / 2)  # centred vertically when it does not fill the body
        k.table(s, k.LEFT, yt, body_w, spec["header"], spec["rows"], spec.get("col_widths"), row_h=row_h)
    elif t == "rating_matrix":
        cells = [list(r) for r in spec["cells"]]
        k.rating_matrix(s, k.LEFT, y, spec["rows"], spec["columns"], cells,
                        labels=tuple(spec["legend"]) if spec.get("legend") else ("Strong", "Weak", "Not offered"))
    elif t == "cards":
        k.cards(s, spec["items"], top=y, cols=spec.get("cols", 3),
                **({"bottom": 5.70} if spec.get("footnote") else {}))  # end above the footnote row
    elif t == "two_charts":
        two_charts(s, spec)
    elif t == "risk_matrix":
        k.risk_matrix(s, spec["risks"], [tuple(x) for x in spec["types"]], top=y,
                      **({"bottom": 5.70} if spec.get("footnote") else {}))
    elif t == "value_chain":
        k.value_chain(s, spec["steps"], top=y)
    else:
        raise BuildError(f"unknown slide type '{t}'")
    if spec.get("footnote"):
        k.footnote(s, 5.78, spec["footnote"], w=body_w + 0.2)
    return s


def chapter_specs(market, c):
    """The chapter's slide specs with the section tracker filled in (spec: chapter name,
    then the position when the chapter has more than one slide)."""
    data = load_slides(market, c["key"])
    specs = data["slides"]
    for i, sp in enumerate(specs, 1):
        sp["tracker"] = c["name"] + (f" · {i} of {len(specs)}" if len(specs) > 1 else "")
    return specs, data


def validate_chapter(market, c, cfg):
    facts, ferr = check_facts(market, c["key"], cfg)
    by_id = {f["id"]: f for f in facts}
    specs, _ = chapter_specs(market, c)
    errors = list(ferr)
    for i, sp in enumerate(specs, 1):
        for fld in ("type", "title", "so_what", "sources", "notes", "facts"):
            if not sp.get(fld):
                errors.append(f"slide {i}: missing '{fld}'")
        missing, bad = untraced_numbers(sp, by_id)
        if missing:
            errors.append(f"slide {i}: facts {missing} are not in facts/{c['key']}.json")
        if bad:
            errors.append(f"slide {i}: numbers that trace to no listed fact: {bad} "
                          f"(add the fact, or a 'derived' entry with the calculation)")
        for line in sp.get("so_what", []):
            if line.rstrip().endswith("."):
                errors.append(f"slide {i}: So what ends with a full stop: '{line[-50:]}'")
        if "—" in json.dumps(sp, ensure_ascii=False):
            errors.append(f"slide {i}: em dash")
        if len(sp.get("title", "")) > check_deck.TITLE_CHARS_2_LINES:
            errors.append(f"slide {i}: action title longer than 2 lines")
    return errors


def draft_deck(market, plan, st):
    """Cover + every chapter built so far (any step but pending), numbered in order.
    Returns (path, pages)."""
    prs = k.new_deck()
    k.cover(prs, plan["title"], plan["date"])
    pages, n = {}, 1
    for c in plan["chapters"]:
        if st["chapters"][c["key"]]["step"] == "pending":
            continue
        specs, _ = chapter_specs(market, c)
        pages[c["key"]] = list(range(n + 1, n + 1 + len(specs)))
        for sp in specs:
            n += 1
            build_slide(prs, sp, n)
    out = wdir(market) / "draft.pptx"
    prs.save(out)
    return out, pages


def build(market, key, render=True):
    plan = load_plan(market)
    st = load_state(market, plan)
    cfg = load_cfg(market)
    c = chapter(plan, key)
    rec = st["chapters"][key]
    SOURCE_NOTES.clear()
    errors = validate_chapter(market, c, cfg)
    if errors:
        raise BuildError("chapter not built:\n  " + "\n  ".join(errors))
    old_step = rec["step"]
    # a build after a checker round is the fix; a done chapter stays done (deck-level fixes)
    rec["step"] = {"pending": "built", "built": "built", "checked": "fixed", "fixed": "fixed",
                   "done": "done"}[old_step]
    out, pages = draft_deck(market, plan, st)
    _, issues = check_deck.check(str(out), set(pages[key]))
    errs = [x for x in issues if x["level"] == "error"]
    if errs:  # the state is not saved: the chapter stays at its old step
        raise BuildError("check_deck errors on this chapter's slides:\n  " +
                         "\n  ".join(f"slide {x['slide']}: {x['code']} {x['msg']}" for x in errs))
    rec["built_at"] = datetime.now().isoformat(timespec="seconds")
    rec["input_hash"] = inputs_hash(market, [key])
    save_state(market, st)
    previews = []
    if render:
        from render_previews import render as render_png
        pdir = wdir(market) / "previews" / key
        if pdir.exists():
            shutil.rmtree(pdir)
        previews = [str(p) for p in render_png(out, pdir, pages[key])]
    return {"chapter": key, "draft": str(out), "slides_in_draft": pages[key], "source_notes": list(SOURCE_NOTES),
            "warnings": [f"slide {x['slide']}: {x['code']} {x['msg']}" for x in issues if x["level"] != "error"],
            "previews": previews}


# ---------------------------------------------------------------- build state
def state_path(market):
    return wdir(market) / STATE_FILE


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def new_state(plan):
    return {"market": plan["market"], "created": now_iso(), "updated": now_iso(),
            "chapters": {c["key"]: {"step": "pending", "checks": []} for c in plan["chapters"]},
            "deck": {"step": "pending", "checks": []}}


def legacy_plan(plan):
    """A build started before build_state.json kept its progress in plan.json."""
    return any("status" in c for c in plan["chapters"])


def load_state(market, plan=None):
    plan = plan or load_plan(market)
    p = state_path(market)
    if not p.exists():
        if legacy_plan(plan):
            raise BuildError(f"this build was made before {STATE_FILE}: run `build_deck.py migrate --market "
                             f"{market}` to see the state it would create, then `migrate --write`")
        raise BuildError(f"no {p.relative_to(ROOT)}; run init")
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
        chapters, deck = st["chapters"], st["deck"]
    except (ValueError, KeyError, TypeError) as exc:
        raise BuildError(f"{p.relative_to(ROOT)} is damaged ({type(exc).__name__}: {exc}). Restore it by hand; "
                         f"the build never restarts by itself, so no finished chapter is lost")
    missing = [c["key"] for c in plan["chapters"] if c["key"] not in chapters]
    bad = [kk for kk, r in chapters.items() if r.get("step") not in CH_STEPS]
    if missing or bad or deck.get("step") not in DECK_STEPS:
        raise BuildError(f"{p.relative_to(ROOT)} does not match plan.json (chapters missing {missing}, "
                         f"unknown steps {bad}); restore it by hand")
    return st


def save_state(market, st):
    st["updated"] = now_iso()
    p = state_path(market)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)  # never a half-written state file


def inputs_hash(market, keys, extra=()):
    """SHA-256 over the chapters' facts and slides files (and any extra files)."""
    h = hashlib.sha256()
    for kk in keys:
        for sub in ("facts", "slides"):
            p = wdir(market) / sub / f"{kk}.json"
            h.update(f"{sub}/{kk}\0".encode())
            h.update(p.read_bytes() if p.exists() else b"<missing>")
    for p in extra:
        h.update(f"{p.name}\0".encode())
        h.update(p.read_bytes() if p.exists() else b"<missing>")
    return h.hexdigest()


def all_checks(st):
    return [c for r in list(st["chapters"].values()) + [st["deck"]] for c in r["checks"]]


def integrity(st):
    return fnd.verify(all_checks(st), ROOT)


def require_integrity(st):
    probs = integrity(st)
    if probs:
        raise BuildError("findings files changed:\n  " + "\n  ".join(probs))


def require_fresh_chapter(market, key, rec):
    if rec.get("input_hash") != inputs_hash(market, [key]):
        raise BuildError(f"facts/{key}.json or slides/{key}.json changed after the last build: build again")


def record_round(market, rec, mode, name, findings):
    n = len(rec["checks"]) + 1
    if n > MAX_ROUNDS:
        raise BuildError(f"{name} already had {MAX_ROUNDS} checker rounds; close it "
                         f"({'deck-done' if name == 'deck' else 'chapter-done'}, --accept-open for open must-fix)")
    if n == 2 and rec["checks"][0]["must_fix"] == 0:
        raise BuildError(f"round 2 only follows a round 1 with must-fix findings; {name} round 1 had none: close it")
    expected = wdir(market) / "checks" / f"{name}.r{n}.md"
    if Path(findings).resolve() != expected.resolve():
        raise BuildError(f"save the checker's output verbatim as {expected.relative_to(ROOT).as_posix()} "
                         f"(round {n}), then pass that file")
    try:
        r = fnd.read_round(expected, ROOT, mode, load_plan(market)["market"], n,
                           None if mode == "deck" else name)
    except fnd.FindingsError as exc:
        raise BuildError(str(exc))
    rec["checks"].append(r)
    return r


def close_record(rec, name, accept_open):
    """The rules for closing a chapter or the deck after its checker rounds."""
    if not rec["checks"]:
        raise BuildError(f"{name}: no checker round recorded yet (check-round / deck-check)")
    last = rec["checks"][-1]
    if accept_open and last["round"] < MAX_ROUNDS:
        raise BuildError(f"--accept-open is allowed only after round {MAX_ROUNDS}; {name} is at round {last['round']}")
    if last["must_fix"]:
        if last["round"] < MAX_ROUNDS:
            raise BuildError(f"{name}: round {last['round']} has {last['must_fix']} must-fix findings: fix them, "
                             f"build again and run checker round {last['round'] + 1}")
        if not accept_open:
            raise BuildError(f"{name}: round {last['round']} still has {last['must_fix']} must-fix findings: fix "
                             f"them, or close with --accept-open (listed under 'Unresolved must-fix' in the "
                             f"report; the deck stays a draft)")
        rec["unresolved_must_fix"] = {"count": last["must_fix"], "file": last["file"], "summary": last["summary"],
                                      "fixes_built_after_check": rec["step"] == "fixed", "accepted": now_iso()}
    else:
        rec.pop("unresolved_must_fix", None)
    rec["step"], rec["done_at"] = "done", now_iso()


def check_round(market, key, findings):
    plan = load_plan(market)
    st = load_state(market, plan)
    chapter(plan, key)
    rec = st["chapters"][key]
    if rec["step"] not in ("built", "fixed"):
        raise BuildError(f"chapter '{key}' is '{rec['step']}': a checker round comes right after a build "
                         f"(pending: build it; checked: fix and build again; done: closed)")
    require_integrity(st)
    require_fresh_chapter(market, key, rec)
    r = record_round(market, rec, "chapter", key, findings)
    rec["step"] = "checked"
    save_state(market, st)
    return r, next_step(plan, st)


def chapter_done(market, key, accept_open=False):
    plan = load_plan(market)
    st = load_state(market, plan)
    chapter(plan, key)
    rec = st["chapters"][key]
    if rec["step"] == "done":
        raise BuildError(f"chapter '{key}' is already done")
    if rec["step"] == "pending":
        raise BuildError(f"chapter '{key}' is not built yet")
    if rec["step"] == "built":
        raise BuildError(f"chapter '{key}': no checker round recorded yet (call the checker, then check-round)")
    require_integrity(st)
    require_fresh_chapter(market, key, rec)
    close_record(rec, f"chapter '{key}'", accept_open)
    save_state(market, st)
    return next_step(plan, st)


def migrated_state(market):
    """The build_state.json a build from before it would get, from plan.json's statuses
    (approved = done: approved by Michael chapter by chapter, before the checker existed)."""
    plan = load_plan(market)
    if state_path(market).exists():
        raise BuildError(f"{state_path(market).relative_to(ROOT)} already exists")
    if not legacy_plan(plan):
        raise BuildError("plan.json has no chapter statuses: nothing to migrate")
    st = new_state(plan)
    st["migrated"] = {"from": "plan.json", "at": now_iso(),
                      "note": "chapters approved by Michael one at a time, before the checker; no checker rounds"}
    steps = {"approved": "done", "built": "built", "facts_ok": "pending", "pending": "pending"}
    for c in plan["chapters"]:
        rec = st["chapters"][c["key"]]
        rec["step"] = steps.get(c.get("status", "pending"), "pending")
        if rec["step"] != "pending":
            rec["built_at"] = c.get("built")
            rec["input_hash"] = inputs_hash(market, [c["key"]])
        if rec["step"] == "done":
            rec["done_at"] = c.get("approved")
            rec["approved_by"] = "Michael (before the checker)"
    a = plan.get("assembled")
    if a:
        entry = next((v for v in versions_log(market) if v.get("file") == a["file"]), {})
        d = st["deck"]
        d.update(step="done" if plan.get("storyline") == "approved" else "assembled", file=a["file"],
                 assembled_at=a.get("at"))
        if entry and entry.get("status", "published") == "published":  # entries before "status" were published
            d["published"] = entry.get("published")
    return st


def migrate(market, write=False):
    st = migrated_state(market)
    if write:
        save_state(market, st)
    return st


def versions_log(market):
    p = mdir(market) / "deck" / "versions.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


# ---------------------------------------------------------------- storyline and assembly
def check_storyline(market, mark_approved=False):
    plan = load_plan(market)
    p = wdir(market) / "storyline.json"
    if not p.exists():
        raise BuildError("no work/storyline.json")
    st = json.loads(p.read_text(encoding="utf-8"))
    errors = []
    state = load_state(market, plan)
    pending = [c["key"] for c in plan["chapters"] if state["chapters"][c["key"]]["step"] != "done"]
    if pending:
        errors.append(f"chapters not done yet (checked and closed): {pending}")
    errors += storyline_errors(plan, st)
    if errors:
        raise BuildError("storyline:\n  " + "\n  ".join(errors))
    if mark_approved:
        plan["storyline"] = "approved"
        m = re.search(r"Data to ([^;.)]+)", st["sources"])
        plan["data_cutoff"] = m.group(1).strip() if m else plan.get("data_cutoff")
        save_plan(market, plan)
    return st


def storyline_errors(plan, st):
    """The executive summary's own rules (also used by update_deck.py --from-build)."""
    errors = []
    for fld in ("title", "bottom_line", "rows", "sources"):
        if not st.get(fld):
            errors.append(f"storyline.json: missing '{fld}'")
    keys = [c["key"] for c in plan["chapters"]]
    row_keys = [r.get("chapter") for r in st.get("rows", [])]
    # Spec: "Pick the 5 to 7 chapter so whats that support or test that bottom line" -
    # one bullet per chosen chapter, each chapter at most once (not every chapter).
    unknown = [k_ for k_ in row_keys if k_ not in keys]
    if unknown:
        errors.append(f"executive summary rows name unknown chapters: {unknown}")
    if len(set(row_keys)) != len(row_keys):
        errors.append(f"executive summary rows repeat a chapter: {row_keys}")
    if not (5 <= len(row_keys) <= 7) and len(keys) >= 5:
        errors.append("the executive summary has 5 to 7 bullets, one per chosen chapter (spec)")
    if plan.get("data_cutoff") is None and "Data to" not in st.get("sources", ""):
        errors.append("state the data cut-off in the executive summary's sources line ('Data to ...')")
    return errors


FILING_RE = re.compile(r"mayafiles|maya\.tase|tase\.co\.il|sec\.gov|\b20-F\b|\b10-K\b|annual report|periodic report|"
                       r"financial statements|דוח תקופתי|דוחות כספיים", re.I)


def source_rating(f):
    """The appendix rating of a fact's source, by the source's type (spec: high/low):
    High: official bodies (regulators, ministries, system operator), company filings
    (Maya / TASE, 20-F, annual and periodic reports), international bodies.
    Low: press, aggregators and ranking sites, law firms and rating agencies, a company's
    own statements (presentations, websites, unaudited claims), anything else."""
    tier = f.get("tier")
    if tier in ("official", "international"):
        return "High"
    if tier == "company":
        return "High" if FILING_RE.search(f"{f.get('url', '')} {f.get('source', '')}") else "Low"
    return "Low"


def source_key(f):
    """One appendix row per source document: the saved copy, else the URL without query or
    fragment, else the source name."""
    if f.get("source_file"):
        return "file:" + Path(str(f["source_file"])).name
    u = up.urlsplit(f.get("url") or "")
    return f"url:{u.netloc.lower()}{u.path}" if u.netloc else "name:" + f.get("source", "?")


def appendix_specs(market, plan):
    """Sources (one row per source document, only facts a slide uses) with a high/low
    reliability rating (spec), estimation methods and gaps, from the fact bases."""
    sources, estimates, gaps = {}, [], []
    for c in plan["chapters"]:
        fb = load_facts(market, c["key"])
        try:
            used_ids = {i for sp in chapter_specs(market, c)[0] for i in sp.get("facts") or []}
        except BuildError:
            used_ids = None  # no slides file: count every fact
        for f in fb.get("facts", []):
            if f.get("estimate"):
                # An estimate restated from another chapter ends "(chapter N)": the
                # appendix lists it once, under the chapter that built it.
                if not re.search(r"\(chapter \d+\)\s*$", f["claim"]):
                    estimates.append([f["claim"], f["method"], f["confidence"].capitalize()])
                continue
            if used_ids is not None and f.get("id") not in used_ids:
                continue  # in the fact base but on no slide: not a source of this deck
            s = sources.setdefault(source_key(f), {"names": [], "used": [], "ratings": set(), "flags": []})
            if f["source"] not in s["names"]:
                s["names"].append(f["source"])
            if c["name"] not in s["used"]:
                s["used"].append(c["name"])
            s["ratings"].add(source_rating(f))
            for fl in f.get("weak_flags") or []:
                if fl not in s["flags"]:
                    s["flags"].append(fl)
        gaps += [[g["item"], c["name"], g.get("why", "not disclosed")] for g in fb.get("gaps", [])]
    src_rows = [[min(v["names"], key=len), ", ".join(v["used"]), "Low" if "Low" in v["ratings"] else "High",
                 "; ".join(v["flags"]) or "none"]
                for v in sorted(sources.values(), key=lambda v: min(v["names"], key=len).lower())]
    cut = plan.get("data_cutoff") or "see executive summary"
    specs = []

    def row_height(row, widths):
        # Wrapped height of a 12pt table row: about 0.072 in a character, 0.17 in a line
        # plus cell margins (measured on the rendered appendix).
        lines = max(max(1, -(-len(str(t)) * 0.072 // (w - 0.15))) for t, w in zip(row, widths))
        return max(0.34, lines * 0.17 + 0.15)

    def chunks(rows, title, header, widths, tracker, foot):
        # Split by height, not a fixed row count, so no table runs past the footnote.
        budget = k.SOURCES_Y - 0.1 - k.BODY_TOP - 0.34
        pages, cur, used = [], [], 0.0
        for r in rows:
            h = row_height(r, widths)
            if cur and (used + h > budget or len(cur) >= APPENDIX_ROWS):
                pages.append(cur)
                cur, used = [], 0.0
            cur.append(r)
            used += h
        pages.append(cur)
        for part in pages:
            part = part or [["none"] + [""] * (len(header) - 1)]
            specs.append({"tracker": tracker, "title": title, "header": header, "rows": part,
                          "col_widths": widths, "footnote": foot,
                          "notes": "Full links are in each slide's speaker notes."})
    chunks(src_rows, "Sources and reliability: every number traces to a page opened from these sources",
           ["Source", "Used for", "Reliability", "Weak-data flags"], [3.9, 3.3, 1.2, 3.16], "Appendix · Sources",
           f"Reliability by source type. High: official bodies, company filings, international bodies. Low: press, "
           f"aggregators and rankings, law firms and rating agencies, a company's own claims. Data to {cut}")
    if estimates:
        chunks(estimates, "Every estimate in this report, how it was built and how far to trust it",
               ["Estimate", "Method", "Confidence"], [3.6, 6.26, 1.7], "Appendix · Estimation methods",
               "Estimates are shown in italics with 'Est.' on the slides where they appear")
    if gaps:
        chunks(gaps, "Data gaps: figures not disclosed or not found in an opened source",
               ["Item", "Chapter", "Why"], [4.4, 3.2, 3.96], "Appendix · Data gaps",
               "Gaps are never filled from memory; each is shown as n/a or not disclosed on its slide")
    return specs


def deck_file_name(plan):
    base = re.sub(r"\s+Market$", "", plan["market_name"]).strip()
    return f"{base} Market Report, {plan['date']} (v1).pptx"


def deck_inputs_hash(market, plan):
    return inputs_hash(market, [c["key"] for c in plan["chapters"]], extra=[wdir(market) / "storyline.json"])


def assemble(market, render=True):
    plan = load_plan(market)
    state = load_state(market, plan)
    d = state["deck"]
    if d["step"] == "done":
        raise BuildError("the deck is closed (deck-done); nothing to assemble")
    st = check_storyline(market)
    if plan["storyline"] != "approved":
        raise BuildError("the storyline is not final yet (storyline --approve)")
    prs, pages = compose(market, plan, st)
    ddir = mdir(market) / "deck"
    out = ddir / deck_file_name(plan)
    return _save_assembled(market, plan, state, d, prs, pages, out, render)


def compose(market, plan, st):
    """Cover, executive summary, every chapter, appendix -> (presentation, first page of
    each chapter). Reads facts/slides/storyline from wdir(market)."""
    prs = k.new_deck()
    k.cover(prs, plan["title"], plan["date"])
    pages, n = {}, 2
    for c in plan["chapters"]:
        specs, _ = chapter_specs(market, c)
        pages[c["key"]] = n + 1
        n += len(specs)
    rows = [{"chapter": next(c["name"] for c in plan["chapters"] if c["key"] == r["chapter"]).split(" and ")[0]
             if not r.get("label") else r["label"], "text": r["text"], "page": pages[r["chapter"]]}
            for r in st["rows"]]
    k.exec_summary(prs, {"title": st["title"], "rows": rows, "bottom_line": st["bottom_line"],
                         "sources": st["sources"], "notes": st.get("notes", "Executive summary: see each chapter")}, 2)
    num = 2
    for c in plan["chapters"]:
        specs, _ = chapter_specs(market, c)
        for sp in specs:
            num += 1
            build_slide(prs, sp, num)
    for sp in appendix_specs(market, plan):
        num += 1
        k.appendix_slide(prs, sp, num)
    return prs, pages


def _save_assembled(market, plan, state, d, prs, pages, out, render):
    ddir = mdir(market) / "deck"
    log = versions_log(market)
    old = next((i for i, v in enumerate(log) if v.get("file") == out.name), None)
    if out.exists() or old is not None:
        # only a draft from this build is replaced (after deck fixes); a published file never is
        if old is None or log[old].get("status") != "draft" or d["step"] == "pending":
            raise BuildError(f"{out.name} exists and is not this build's draft; not overwriting")
    prs.save(out)
    n_slides, issues = check_deck.check(str(out))
    errors = [x for x in issues if x["level"] == "error"]
    entry = {"version": 1, "file": out.name, "date": date.today().isoformat(), "status": "draft",
             "published": None, "built": now_iso(), "data_cutoff": plan.get("data_cutoff"),
             "chapters": [c["key"] for c in plan["chapters"]], "slides": n_slides, "font": k.FONT}
    if old is None:
        log.append(entry)
    else:
        log[old] = entry
    (ddir / "versions.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    plan["assembled"] = {"file": out.name, "pages": pages, "slides": n_slides, "at": now_iso()}
    save_plan(market, plan)
    d["step"] = {"pending": "assembled", "assembled": "assembled", "checked": "fixed", "fixed": "fixed"}[d["step"]]
    d.update(file=out.name, assembled_at=now_iso(), input_hash=deck_inputs_hash(market, plan),
             deck_sha256=fnd.sha256(out))
    save_state(market, state)
    previews = []
    if render:
        from render_previews import render as render_png
        previews = [str(p) for p in render_png(out, wdir(market) / "previews" / "final")]
    return {"deck": str(out), "slides": n_slides, "errors": len(errors),
            "issues": [f"{x['level']} slide {x['slide']}: {x['code']} {x['msg']}" for x in issues],
            "previews": previews}


def key_facts(market):
    plan = load_plan(market)
    if not plan.get("assembled"):
        raise BuildError("assemble the deck first")
    pages = plan["assembled"]["pages"]
    lines = [f"# Deck key facts: {plan['market_name']}", "",
             f"Deck: {plan['assembled']['file']}",
             f"Data cut-off: {plan.get('data_cutoff') or 'see executive summary'}", "",
             "How the weekly digest uses this file:",
             '- Compare each story with the facts below and name the slide it affects, e.g. "Key players p.10: <company> profit"',
             '- Say a figure changed only if the article states the new figure; otherwise write "may affect"',
             '- "Watch for" lists the news that should trigger a Deck impact item',
             "- Reliability: High unless marked. Weak = aggregator, unverified or analyst estimate (Est.)", ""]
    gaps = []
    for c in plan["chapters"]:
        specs, data = chapter_specs(market, c)
        first = pages[c["key"]]
        pr = f"p.{first}" if len(specs) == 1 else f"p.{first}-{first + len(specs) - 1}"
        lines += [f"## {pr} {c['name']}", "", "| Fact | Value | As of | Source | Reliability |", "|---|---|---|---|---|"]
        fb = load_facts(market, c["key"])
        for f in fb.get("facts", []):
            v = f["value"]
            v = ", ".join(str(x) for x in v) if isinstance(v, list) else str(v)
            v = f"{v} {f.get('unit', '')}".strip()
            if f.get("estimate"):
                lines.append(f"| {f['claim']} | {v} | Est. | Our estimate ({f['method']}) | Weak (Est.) |")
            else:
                flags = f" ({', '.join(f['weak_flags'])})" if f.get("weak_flags") else ""
                lines.append(f"| {f['claim']} | {v} | {f.get('as_of', '')} | {f['source']} | "
                             f"{f['reliability'].capitalize()}{flags} |")
        lines.append("")
        if data.get("watch_for"):
            lines += [f"Watch for: {'; '.join(data['watch_for'])}.", ""]
        gaps += [f"- {g['item']} ({c['name']})" for g in fb.get("gaps", [])]
    lines += ["## Known gaps in the deck", ""] + (gaps or ["- none"]) + [""]
    out = wdir(market) / "deck-key-facts.proposed.md"
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))
    return out


# ---------------------------------------------------------------- whole-deck check, report, publish
def require_fresh_deck(market, plan, d):
    f = mdir(market) / "deck" / (d.get("file") or "")
    if d.get("input_hash") != deck_inputs_hash(market, plan) or not f.is_file() \
            or fnd.sha256(f) != d.get("deck_sha256"):
        raise BuildError("chapters, storyline or the deck file changed after the last assemble: assemble again")


def deck_check(market, findings):
    plan = load_plan(market)
    st = load_state(market, plan)
    d = st["deck"]
    if d["step"] not in ("assembled", "fixed"):
        raise BuildError(f"the deck is '{d['step']}': a whole-deck round comes right after assemble")
    require_integrity(st)
    require_fresh_deck(market, plan, d)
    r = record_round(market, d, "deck", "deck", findings)
    d["step"] = "checked"
    save_state(market, st)
    return r, next_step(plan, st)


def deck_done(market, accept_open=False):
    plan = load_plan(market)
    st = load_state(market, plan)
    d = st["deck"]
    if d["step"] == "done":
        raise BuildError("the deck is already done")
    if d["step"] == "pending":
        raise BuildError("the deck is not assembled yet")
    if d["step"] == "assembled":
        raise BuildError("the deck: no checker round recorded yet (call the checker, then deck-check)")
    require_integrity(st)
    require_fresh_deck(market, plan, d)
    close_record(d, "the deck", accept_open)
    save_state(market, st)
    return next_step(plan, st)


def unresolved(st):
    """Chapters (and the deck) closed with open must-fix findings, or awaiting Michael."""
    out = []
    for kk, r in list(st["chapters"].items()) + [("deck", st["deck"])]:
        if r.get("unresolved_must_fix"):
            out.append((kk, r["unresolved_must_fix"]))
        elif awaiting_michael(r):
            last = r["checks"][-1]
            out.append((kk, {"count": last["must_fix"], "file": last["file"], "summary": last["summary"],
                             "awaiting": True, "fixes_built_after_check": r["step"] == "fixed"}))
    return out


def report(market):
    """The data for the ONE report to Michael (the builder writes the report from it)."""
    plan = load_plan(market)
    st = load_state(market, plan)
    d = st["deck"]
    L = [f"# Build report data: {plan['market_name']}", ""]
    status = f"published {d['published']}" if d.get("published") else "DRAFT (not published; publishing is Michael's decision)"
    L += [f"Deck: {d.get('file') or 'not assembled'} | {status}", f"Resume / next: {next_step(plan, st)}", ""]
    L += ["## Unresolved must-fix", ""]
    un = unresolved(st)
    L += [f"- {kk}: {u['count']} must-fix open after round {MAX_ROUNDS} ({u['file']}); "
          f"{'AWAITING MICHAEL (fix, or he has it closed with --accept-open)' if u.get('awaiting') else 'closed with --accept-open'}; "
          f"{'fixes built after that check, not re-checked' if u['fixes_built_after_check'] else 'no fix built'}; "
          f"checker: \"{u['summary']}\"" for kk, u in un] or ["- none"]
    probs = integrity(st)
    L += ["", "## Findings files", ""] + ([f"- CHANGED OR MISSING: {p}" for p in probs] or
                                          ["- all findings files match the SHA-256 recorded at check-round"])
    L += ["", "## Checker rounds (the checker's own Summary line, quoted)", ""]
    for c in plan["chapters"]:
        rec = st["chapters"][c["key"]]
        head = f"- {c['key']} ({rec['step']})"
        if not rec["checks"]:
            L.append(head + (": no checker rounds (" + rec["approved_by"] + ")" if rec.get("approved_by")
                             else ": no checker rounds yet"))
        for r in rec["checks"]:
            L.append(f"{head} round {r['round']}: \"{r['summary']}\" ({r['file']})")
    for r in d["checks"]:
        L.append(f"- deck ({d['step']}) round {r['round']}: \"{r['summary']}\" ({r['file']})")
    weak, gaps, texts = [], [], []
    for c in plan["chapters"]:
        try:
            fb = load_facts(market, c["key"])
        except BuildError:
            continue
        for f in fb.get("facts", []):
            texts.append(str(f.get("url", "")))
            if f.get("estimate"):
                weak.append(f"| {c['key']} | {f.get('id')} | {f.get('claim', '')[:90]} | Est. ({f.get('confidence')}) "
                            f"| our estimate |")
            elif f.get("weak_flags") or f.get("reliability") == "low":
                flags = ", ".join(f.get("weak_flags") or []) or "low reliability"
                weak.append(f"| {c['key']} | {f.get('id')} | {f.get('claim', '')[:90]} | {flags} | {f.get('source')} |")
        gaps += [f"- {g.get('item')} ({c['key']}): {g.get('why', 'not disclosed')}" for g in fb.get("gaps", [])]
    L += ["", "## Weak data", "", "| Chapter | Fact | Claim | Flags | Source |", "|---|---|---|---|---|"]
    L += weak or ["| none | | | | |"]
    L += ["", "## Gaps", ""] + (gaps or ["- none"])
    for p in [wdir(market) / "log.md", *sorted((wdir(market) / "checks").glob("*.md"))]:
        if p.exists():
            texts.append(p.read_text(encoding="utf-8", errors="replace"))
    pr = fnd.prompted(fnd.hosts_in(texts), ROOT)
    L += ["", "## Domains that asked for permission (proposed allow lines, Michael decides)", ""]
    L += [f'- "{x}",' for x in pr["proposed"]] or ["- none"]
    if pr["local"]:
        L += ["", "Saved in .claude/settings.local.json by 'don't ask again' answers (active now; keep or remove):"]
        L += [f'- "{x}"' for x in pr["local"]]
    return "\n".join(L) + "\n"


def publish(market, accept_unresolved=False):
    """After Michael approves the deck: mark it published and save deck-key-facts.md."""
    plan = load_plan(market)
    st = load_state(market, plan)
    d = st["deck"]
    if d["step"] != "done":
        raise BuildError(f"the deck is '{d['step']}': finish the whole-deck check (deck-done) first")
    if d.get("published"):
        raise BuildError(f"already published {d['published']}")
    require_integrity(st)
    require_fresh_deck(market, plan, d)
    un = unresolved(st)
    if un and not accept_unresolved:
        raise BuildError(f"unresolved must-fix findings in {[kk for kk, _ in un]}: the deck stays a draft unless "
                         f"Michael accepts them (--accept-unresolved)")
    kf_new, kf = wdir(market) / "deck-key-facts.proposed.md", mdir(market) / "deck" / "deck-key-facts.md"
    if not kf_new.exists():
        raise BuildError("run key-facts first (work/deck-key-facts.proposed.md)")
    if kf.exists():
        raise BuildError(f"{kf.relative_to(ROOT)} exists; not overwriting")
    log = versions_log(market)
    i = next((i for i, v in enumerate(log) if v.get("file") == d["file"] and v.get("status") == "draft"), None)
    if i is None:
        raise BuildError(f"no draft entry for {d['file']} in versions.json")
    log[i].update(status="published", published=now_iso(),
                  **({"accepted_unresolved": [kk for kk, _ in un]} if un else {}))
    (mdir(market) / "deck" / "versions.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    shutil.copy2(kf_new, kf)
    d["published"] = log[i]["published"]
    save_state(market, st)
    return log[i]


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="/build-deck helper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    names = ("init", "status", "migrate", "check-facts", "build", "check-round", "chapter-done", "approve",
             "storyline", "assemble", "deck-check", "deck-done", "key-facts", "report", "publish")
    for name in names:
        sp = sub.add_parser(name, help="the same as chapter-done (older name)" if name == "approve" else None)
        sp.add_argument("--market", required=True)
        if name == "init":
            sp.add_argument("--title", required=True)
            sp.add_argument("--date", required=True)
            sp.add_argument("--chapters")
        if name in ("check-facts", "build", "check-round", "chapter-done", "approve"):
            sp.add_argument("--chapter", required=True)
        if name in ("check-round", "deck-check"):
            sp.add_argument("--findings", required=True, help="the checker's output, saved verbatim")
        if name in ("chapter-done", "approve", "deck-done"):
            sp.add_argument("--accept-open", action="store_true",
                            help=f"close with must-fix findings still open (only after round {MAX_ROUNDS})")
        if name in ("build", "assemble"):
            sp.add_argument("--no-render", action="store_true")
        if name == "storyline":
            sp.add_argument("--approve", action="store_true", help="mark the checked storyline final for assembly")
        if name == "migrate":
            sp.add_argument("--write", action="store_true", help="save the state (default: only print it)")
        if name == "publish":
            sp.add_argument("--accept-unresolved", action="store_true",
                            help="Michael accepts the unresolved must-fix findings")
    a = ap.parse_args()
    try:
        if a.cmd == "init":
            p = init(a.market, a.title, a.date, a.chapters.split(",") if a.chapters else None)
            print(f"Plan: {[c['key'] for c in p['chapters']]}\nNext: {next_step(p, load_state(a.market, p))}")
        elif a.cmd == "status":
            p = load_plan(a.market)
            for w in digest_warning():
                print(f"WARNING: {w}")
            st = load_state(a.market, p)
            for prob in integrity(st):
                print(f"WARNING: findings file {prob}")
            for c in p["chapters"]:
                r = st["chapters"][c["key"]]
                extra = f"  round {len(r['checks'])}: {r['checks'][-1]['summary']}" if r["checks"] else ""
                print(f"  {c['key']:13} {r['step']:8}{extra}")
            d = st["deck"]
            print(f"  storyline     {p['storyline']}\n  deck          {d['step']}"
                  f"{' (published)' if d.get('published') else ''}")
            print(f"Resume: {next_step(p, st)}")
        elif a.cmd == "migrate":
            st = migrate(a.market, write=a.write)
            print(json.dumps(st, indent=1, ensure_ascii=False))
            print(f"{'Wrote' if a.write else 'Would write (run with --write to save)'} "
                  f"{state_path(a.market).relative_to(ROOT).as_posix()}")
        elif a.cmd == "check-facts":
            SOURCE_NOTES.clear()
            facts, errors = check_facts(a.market, a.chapter)
            for e in errors:
                print(f"ERROR {e}")
            for n_ in SOURCE_NOTES:
                print(f"NOTE  {n_}")
            print(f"{len(facts)} facts, {len(errors)} errors")
            return 1 if errors else 0
        elif a.cmd == "build":
            print(json.dumps(build(a.market, a.chapter, render=not a.no_render), indent=1))
        elif a.cmd == "check-round":
            r, nxt = check_round(a.market, a.chapter, a.findings)
            print(f"Round {r['round']} recorded ({r['file']}, sha256 {r['sha256'][:12]}): {r['summary']}\nNext: {nxt}")
        elif a.cmd in ("chapter-done", "approve"):
            print(f"Chapter '{a.chapter}' done. Next: {chapter_done(a.market, a.chapter, a.accept_open)}")
        elif a.cmd == "storyline":
            check_storyline(a.market, mark_approved=a.approve)
            print("Storyline final for assembly" if a.approve else "Storyline OK")
        elif a.cmd == "deck-check":
            r, nxt = deck_check(a.market, a.findings)
            print(f"Deck round {r['round']} recorded ({r['file']}, sha256 {r['sha256'][:12]}): {r['summary']}\nNext: {nxt}")
        elif a.cmd == "deck-done":
            print(f"Deck done. Next: {deck_done(a.market, a.accept_open)}")
        elif a.cmd == "report":
            print(report(a.market), end="")
        elif a.cmd == "publish":
            e = publish(a.market, a.accept_unresolved)
            print(f"Published {e['file']} ({e['published']}); deck/deck-key-facts.md saved")
        elif a.cmd == "assemble":
            print(json.dumps(assemble(a.market, render=not a.no_render), indent=1))
        elif a.cmd == "key-facts":
            print(f"Wrote {key_facts(a.market)}; show it to Michael before saving it as deck/deck-key-facts.md")
    except BuildError as exc:
        print(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
