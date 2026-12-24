"""Test the deck tools: deck_kit, check_deck, update_deck, render_previews.

  A. deck_kit builds a cover, a native column chart slide (split bar, totals, CAGR
     arrows) and a competitor matrix; check_deck finds 0 errors; the chart is native
     (Edit Data) with Actual, Est., Total and Total is a formula
  B. check_deck finds each rule break put into a copy: Arial, 10pt (a footnote), em dash,
     "billion", So what full stop, missing notes, missing slide number, non-palette colour
  C. update_deck on a made-up market: impact items from a digest; build with replace,
     replace_shape, notes_append and the switch to Aptos; an edit that matches twice
     stops the build; publish refused without a checker round, refused with a round-1
     must-fix (and --accept-open refused in round 1), a round 2 needs a changed candidate;
     a candidate rebuilt after its last round is refused unless --accept-changed; after
     a clean round 2 publish moves v1 to archive/ and writes v2 and versions.json
     with the checker's Summary lines
  H. deck_kit fixes: a split bar's estimated part under 5% of the bar has no dashed
     outline (5% or more keeps it); a share chart with colour_by_size runs navy, Blue 1,
     Blue 2 ... by size, "Other" grey
  D. render_previews renders one slide with PowerPoint
  G. update_deck and /build-deck's build_state.json: an unfinished build stops every
     command but status (exit 1, nothing written); a finished draft deck only warns;
     a published one says nothing; no build_state.json changes nothing
  F. dump_deck (the checker's read-only view): no layout flags on the clean deck A; a
     copy with a shape off the slide and two colliding text boxes gets OFFSLIDE and
     OVERLAP, a label on a chart gets ONCHART, and boxes that only touch get nothing;
     the command line prints text and positions; the file is never changed

Runs in a temporary folder; the real decks are not touched.
Usage:  py scripts/tests/test_deck_tools.py
Exit code 0 if every check passes, 1 otherwise.
"""
import io
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "deck"))
sys.path.insert(0, str(ROOT / "scripts"))
import check_deck  # noqa: E402
import deck_kit as k  # noqa: E402
import update_deck as ud  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.util import Pt  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

checks = []


def check(name, good):
    checks.append((name, bool(good)))


tmp = Path(tempfile.mkdtemp(prefix="decktools_"))

# ---- A
prs = k.new_deck()
cover = k.blank_slide(prs, "cover_bg")
k.text(cover, 0.9, 2.6, 6.5, 1.0, "The test market", 52, bold=True, color="navy")
k.text(cover, 0.9, 3.8, 6.5, 0.5, "November 2026", 22, bold=True, color="teal")
cover.notes_slide.notes_text_frame.text = "Cover"
bars = [{"label": "2024", "value": 100, "kind": "actual"}, {"label": "2025", "value": 120, "kind": "actual"},
        {"label": "2026", "value": 135, "kind": "split", "actual": 128},
        {"label": "2027E", "value": 150, "kind": "estimate"}]
s2 = k.content_slide(prs, {"tracker": "Market size and growth · 1 of 2",
                           "title": "The market grew 20% in 2025 and should pass 150 by 2027 (Est.)",
                           "so_what": ["Growth holds", "Plan for volume"],
                           "sources": "Sources: test source (Nov 2026). 2026-27 = Est.",
                           "notes": "test notes with a source link https://example.com"}, 2)
k.chart_title(s2, k.LEFT, 1.87, 8.4, "Test market size, end of year", "USD B")
gf, centres, bw = k.column_chart(s2, k.LEFT, 3.12, 7.5, 2.62, bars)
k.cagr_arrows(s2, 2.84, centres, bw, [{"from": 0, "to": 1, "text": "+20%"},
                                     {"from": 2, "to": 3, "text": "+11% Est.", "kind": "estimate"}])
k.footnote(s2, 5.76, "Est. 2026-27: latest actual plus a stated growth rate", w=8.55)
s3 = k.content_slide(prs, {"tracker": "Key players and market share · 3 of 3",
                           "title": "Only one player is strong in everything",
                           "so_what": ["Specialists win niches"], "sources": "Sources: test (Nov 2026)",
                           "notes": "ratings method"}, 3)
k.rating_matrix(s3, k.LEFT, 1.84, ["Alpha", "Beta"], ["A", "B", "C"], ["SSW", "WNS"])
deck_a = tmp / "a.pptx"
prs.save(deck_a)
n, issues = check_deck.check(str(deck_a))
errors = [x for x in issues if x["level"] == "error"]
print("A check:", [f"{x['code']} s{x['slide']}: {x['msg']}" for x in issues])
check("A kit deck passes check_deck (0 errors)", not errors)
ch = Presentation(deck_a).slides[1].shapes
chart = next(sh for sh in ch if sh.has_chart).chart
names = [s.name for p in chart.plots for s in p.series]
check("A native chart with Actual, Est. and Total", names == ["Actual", "Est.", "Total"])
import openpyxl  # noqa: E402
wb = openpyxl.load_workbook(io.BytesIO(chart.part.chart_workbook.xlsx_part.blob))
check("A Total in Edit Data is a formula", str(wb.active.cell(2, 4).value).startswith("=IF("))

# ---- B: rule breaks in a copy
p = Presentation(deck_a)
s = p.slides[1]
runs = [r for sh in s.shapes if sh.has_text_frame for para in sh.text_frame.paragraphs for r in para.runs]
runs[1].font.name = "Arial"                                  # FONT
foot = next(sh for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.startswith("Est. 2026"))
foot.text_frame.paragraphs[0].runs[0].font.size = Pt(10)     # SIZE (a footnote)
runs[1].text = runs[1].text + " — and 2 billion more"     # EMDASH, UNITS
sw = next(sh for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.startswith("Growth holds"))
sw.text_frame.paragraphs[0].runs[0].text = "Growth holds."   # FULLSTOP
p.slides[2].notes_slide.notes_text_frame.text = ""           # NOTES
num = next(sh for sh in p.slides[2].shapes if sh.has_text_frame and sh.text_frame.text == "3")
num.text_frame.paragraphs[0].runs[0].text = ""               # NUMBER
from pptx.dml.color import RGBColor  # noqa: E402
runs[0].font.color.rgb = RGBColor.from_string("14263D")      # COLOUR
deck_b = tmp / "b.pptx"
p.save(deck_b)
_, issues = check_deck.check(str(deck_b))
codes = {x["code"] for x in issues if x["level"] == "error"}
print("B codes found:", sorted(codes))
for code in ("FONT", "SIZE", "EMDASH", "UNITS", "FULLSTOP", "NOTES", "NUMBER", "COLOUR"):
    check(f"B check_deck finds {code}", code in codes)

# ---- C: update_deck on a made-up market
ud.ROOT = tmp
mdeck = tmp / "markets" / "m" / "deck"
mdeck.mkdir(parents=True)
(tmp / "markets" / "m" / "digests").mkdir()
p = Presentation(deck_a)
p.slides[1].shapes[0].text_frame.paragraphs[0].runs[0].font.name = "Arial"  # to be switched
v1 = mdeck / "Test Report, November 2026 (v1).pptx"
p.save(v1)
import os  # noqa: E402
os.utime(v1, (1795000000, 1795000000))  # file date 2026-11-18
(tmp / "markets" / "m" / "digests" / "2026-11-29_digest.html").write_text(
    "<html><body><div>Deck impact</div><ul><li>Market size p.2: 2025 size may be affected: new figure 125 "
    "(<a href='https://example.com/a'>Test</a>)</li></ul><div>Run note</div><p>x</p></body></html>", encoding="utf-8")
info, since, items = ud.impact("m")
check("C impact finds the Deck impact item for p.2", len(items) == 1 and items[0]["slide"] == 2)
bad = tmp / "bad.json"
bad.write_text(json.dumps({"slides": [{"slide": 3, "edits": [{"op": "replace", "old": "Alpha"},
                                                              ]}]}), encoding="utf-8")
bad.write_text(json.dumps({"slides": [{"slide": 2, "edits": [{"op": "replace", "old": "e", "new": "E"}]}]}),
               encoding="utf-8")
try:
    ud.build("m", bad, render=False)
    stopped = False
except ud.UpdateError as exc:
    stopped = "must be exactly once" in str(exc)
check("C an edit that matches more than once stops the build", stopped)
good = tmp / "changes.json"
good.write_text(json.dumps({"font": "Aptos", "data_cutoff": "29 Nov 2026", "slides": [
    {"slide": 2, "edits": [
        {"op": "replace", "old": "grew 20% in 2025", "new": "grew 25% in 2025"},
        {"op": "replace_shape", "contains": "Plan for volume", "text": "Growth holds\nPlan for more volume"},
        {"op": "notes_append", "text": "Update v2 (29 Nov 2026): 2025 growth 25%, https://example.com/a"}]}]}),
    encoding="utf-8")
res = ud.build("m", good, render=False)
cand = Presentation(res["candidate"])
t2 = " ".join(sh.text_frame.text for sh in cand.slides[1].shapes if sh.has_text_frame)
check("C build: replace and replace_shape applied", "grew 25% in 2025" in t2 and "Plan for more volume" in t2)
check("C build: notes appended", "Update v2" in cand.slides[1].notes_slide.notes_text_frame.text)
xml = zipfile.ZipFile(res["candidate"]).read("ppt/slides/slide2.xml").decode()
check("C build: every font switched to Aptos", 'typeface="Arial"' not in xml and res["fonts_switched"] >= 1)
check("C build: candidate passes check_deck", res["errors"] == 0)


def round_file(k, must):
    f = ud.work_dir("m", 2) / "checks" / f"deck.r{k}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"# Checker findings: deck m round {k}\nReviewed: candidate\n\nNo findings\n\n"
                 f"Summary: {must} must fix, 0 should fix, 0 for Michael to decide\n", encoding="utf-8")
    return str(f)


def refused(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except ud.UpdateError as exc:
        return str(exc)
    return ""


check("C publish refused without a checker round", "no checker round" in refused(ud.publish, "m"))
ud.check_round("m", round_file(1, 1))
check("C publish refused with a round-1 must-fix", "round 1 has 1 must-fix" in refused(ud.publish, "m"))
check("C publish --accept-open refused in round 1",
      "only after round 2" in refused(ud.publish, "m", accept_open=True))
check("C round 2 refused while the candidate is unchanged", "has not changed" in refused(ud.check_round, "m", round_file(2, 0)))
fixed = tmp / "changes_fixed.json"  # the fix: a changed edit, rebuilt
fixed.write_text(Path(good).read_text(encoding="utf-8").replace("grew 25% in 2025", "grew 24% in 2025"), encoding="utf-8")
res = ud.build("m", str(fixed), render=False)
ud.check_round("m", round_file(2, 0))
fixed.write_text(Path(good).read_text(encoding="utf-8").replace("grew 25% in 2025", "grew 23% in 2025"), encoding="utf-8")
ud.build("m", str(fixed), render=False)  # changed after the last round
check("C publish refused: the candidate changed after its last checker round",
      "changed after checker round 2" in refused(ud.publish, "m"))
pub = ud.publish("m", accept_changed=True)
log = json.loads((mdeck / "versions.json").read_text(encoding="utf-8"))
check("C publish: v1 in archive/, v2 in deck/",
      (mdeck / "archive" / v1.name).exists() and not v1.exists()
      and (mdeck / "Test Report, November 2026 (v2).pptx").exists())
check("C publish --accept-changed: versions.json records v2, changed slide 2, the checker's Summary lines "
      "and 'changed after last check'",
      log[-1]["version"] == 2 and log[-1]["changed_slides"] == [2] and len(log[-1]["checker"]) == 2
      and log[-1]["checker"][1].startswith("Summary: 0 must fix") and log[-1]["changed_after_last_check"] is True)

# ---- H: deck_kit fixes
hp = k.new_deck()
hs = hp.slides.add_slide(hp.slide_layouts[6])
k.column_chart(hs, 0.5, 0.5, 6, 4, [{"label": "2024", "value": 6.8, "kind": "actual"},
                                    {"label": "2025", "value": 7.842, "actual": 7.756, "kind": "split"},
                                    {"label": "2026", "value": 9.0, "actual": 7.0, "kind": "split"}], "0.0")
hk = hp.slides.add_slide(hp.slide_layouts[6])
k.bar_chart(hk, 0.5, 0.5, 6, 4, ["A", "B", "C", "Others"], [{"name": "Share", "values": [3.1, 4.6, 2.0, 90.3]}],
            "0.0", by_size=True)
hpath = tmp / "h.pptx"
hp.save(hpath)
hx = Presentation(hpath)
cxml = hx.slides[0].shapes[-1].chart.part.blob.decode()
est = cxml.split("<c:ser>")[2]  # Actual, Est., Total: the Est. series
pts = {int(i): body for i, body in __import__("re").findall(r'<c:dPt><c:idx val="(\d+)"/>(.*?)</c:dPt>', est, __import__("re").S)}
check("H split bar: an estimated part under 5% has no dashed outline, 5% or more keeps it",
      "prstDash" not in pts.get(1, "") and "<a:noFill/>" in pts.get(1, "") and "prstDash" in pts.get(2, ""))
bxml = hx.slides[1].shapes[-1].chart.part.blob.decode()
cols = __import__("re").findall(r'<c:dPt><c:idx val="(\d+)"/>.*?<a:srgbClr val="([0-9A-F]{6})"', bxml, __import__("re").S)
want = {"1": k.PALETTE["navy"], "0": k.PALETTE["blue1"], "2": k.PALETTE["blue2"], "3": k.PALETTE["grey"]}
check("H share chart by size: navy largest (B), then Blue 1 (A), Blue 2 (C); Others grey",
      dict(cols) == want)

# ---- E: restyle helpers (colour map, italic part of a run)
p = Presentation(deck_a)
s2 = p.slides[1]
first = next(r for sh in s2.shapes if sh.has_text_frame for para in sh.text_frame.paragraphs for r in para.runs)
first.font.color.rgb = RGBColor.from_string("14263D")
counts = k.recolour(p, {"14263D": "0B2545"})
check("E recolour replaces a colour", counts["14263D"] >= 1)
# the kit already writes "Est." italic; an older deck may have it inside a longer run
first.text = "Older text: the market should pass 150 by 2027 (Est.) on current trends"
first.font.italic = False
k.italicise_part(s2, "Est.", within="should pass 150")
runs = [r for sh in s2.shapes if sh.has_text_frame for para in sh.text_frame.paragraphs for r in para.runs
        if "Est." in r.text and "2026-27" not in r.text]
check("E italicise_part makes only that part italic",
      any(r.text == "Est." and r.font.italic for r in runs))
try:
    k.italicise_part(s2, "Est.")
    many = False
except ValueError:
    many = True
check("E italicise_part refuses an ambiguous text", many)

# ---- G
def ud_cli(market_root, *args):
    import subprocess as sp_
    r = sp_.run([sys.executable, "-X", "utf8", str(market_root / "scripts" / "deck" / "update_deck.py"), *args],
                capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


groot = tmp / "g_root"
shutil.copytree(ROOT / "scripts", groot / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
gdeck = groot / "markets" / "g-test" / "deck"
(gdeck / "work").mkdir(parents=True)
shutil.copy(deck_a, gdeck / "G Test Market Report, January 2027 (v1).pptx")
(gdeck / "versions.json").write_text(json.dumps([{"version": 1, "file": "G Test Market Report, January 2027 (v1).pptx",
                                                 "date": "2027-01-10", "data_cutoff": "8 Jan 2027"}]), encoding="utf-8")
c0, o0 = ud_cli(groot, "status", "--market", "g-test")
gstate = gdeck / "work" / "build_state.json"


def gwrite(ch_step, deck_step, published=None):
    gstate.write_text(json.dumps({"chapters": {"size": {"step": ch_step, "checks": []}},
                                  "deck": {"step": deck_step, "checks": [], "file": "x (v1).pptx",
                                           **({"published": published} if published else {})}}), encoding="utf-8")


gwrite("fixed", "pending")
before = sorted(p.name for p in (gdeck / "work").iterdir())
c1, o1 = ud_cli(groot, "impact", "--market", "g-test")
c2, o2 = ud_cli(groot, "status", "--market", "g-test")
check("G update_deck: an unfinished build stops impact (exit 1, nothing written); status only notes it",
      c1 == 1 and "is not finished" in o1 and sorted(p.name for p in (gdeck / "work").iterdir()) == before
      and c2 == 0 and "NOTE:" in o2)
gwrite("done", "done")
c3, o3 = ud_cli(groot, "status", "--market", "g-test")
check("G update_deck: a finished draft deck warns but runs", c3 == 0 and "WARNING:" in o3 and "still a draft" in o3)
gwrite("done", "done", published="2027-01-11T10:00:00")
c4, o4 = ud_cli(groot, "status", "--market", "g-test")
check("G update_deck: a published build, or no build_state.json, adds nothing",
      c4 == 0 and "WARNING" not in o4 and "NOTE" not in o4 and c0 == 0 and "WARNING" not in o0)

# ---- F
import hashlib  # noqa: E402
import subprocess  # noqa: E402
import dump_deck  # noqa: E402
from pptx.util import Inches  # noqa: E402

sha_a = hashlib.sha256(deck_a.read_bytes()).hexdigest()
d_a = dump_deck.dump(str(deck_a))
check("F dump_deck: no layout flags on the clean deck A",
      d_a["slides"] and not [f for s_ in d_a["slides"] for f in s_["flags"]])
lay = Presentation(deck_a)
sl = lay.slides[1]
off = sl.shapes.add_textbox(Inches(12.5), Inches(3.0), Inches(2.0), Inches(0.5))
off.text_frame.text = "Runs past the right edge"
b1 = sl.shapes.add_textbox(Inches(1.0), Inches(6.0), Inches(3.0), Inches(0.5))
b1.text_frame.text = "First label"
b2 = sl.shapes.add_textbox(Inches(2.0), Inches(6.1), Inches(3.0), Inches(0.5))
b2.text_frame.text = "Second label on top"
tb1 = sl.shapes.add_textbox(Inches(6.0), Inches(0.05), Inches(2.0), Inches(0.26))  # empty top margin
tb1.text_frame.text = "Line one"
tb2 = sl.shapes.add_textbox(Inches(6.0), Inches(0.30), Inches(2.0), Inches(0.26))  # touches tb1 by 0.01 in
tb2.text_frame.text = "Line two"
chart = next(x for x in sl.shapes if x.has_chart)
lab = sl.shapes.add_textbox(chart.left + Inches(0.5), chart.top + Inches(0.5), Inches(1.0), Inches(0.3))
lab.text_frame.text = "+12% a year"
deck_f = tmp / "f.pptx"
lay.save(deck_f)
sha_f = hashlib.sha256(deck_f.read_bytes()).hexdigest()
fl = [f for s_ in dump_deck.dump(str(deck_f))["slides"] for f in s_["flags"]]
codes = [f["code"] for f in fl]
check("F dump_deck flags OFFSLIDE, OVERLAP and ONCHART on the broken copy",
      "OFFSLIDE" in codes and any(f["code"] == "OVERLAP" and "First label" in f["msg"] for f in fl)
      and any(f["code"] == "ONCHART" and "+12% a year" in f["msg"] for f in fl))
check("F dump_deck: boxes that only touch are not flagged",
      not any("Line one" in f["msg"] for f in fl))
r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "deck" / "dump_deck.py"), str(deck_f),
                    "--slides", "2"], capture_output=True, text=True, encoding="utf-8")
check("F dump_deck command line: text, positions and flags, exit 0",
      r.returncode == 0 and "Runs past the right edge" in r.stdout and " x" in r.stdout and "OFFSLIDE" in r.stdout)
check("F dump_deck never changes the file",
      hashlib.sha256(deck_a.read_bytes()).hexdigest() == sha_a and hashlib.sha256(deck_f.read_bytes()).hexdigest() == sha_f)

# ---- D
from render_previews import render  # noqa: E402
pngs = render(deck_a, tmp / "png", [2], 800)
check("D render_previews writes a PNG", len(pngs) == 1 and pngs[0].stat().st_size > 5000)

shutil.rmtree(tmp, ignore_errors=True)
print("=== Deck-tools test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
