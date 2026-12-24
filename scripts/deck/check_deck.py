"""
check_deck.py - the machine-checkable part of the deck pre-publish checklist
(specs/Market Report Deck Spec.docx, "Pre-publish checklist", and deck-design-rules.md).

Errors (the deck is not ready):
  FONT      a font other than Aptos (text, tables, charts, theme)
  SIZE      text below 12pt anywhere, footnotes and Est. notes included
  COLOUR    a colour outside the palette (slides and charts)
  EMDASH    an em dash in slide text
  UNITS     billion / million / trillion / bn / mn instead of B, M, T
  FULLSTOP  a So what sentence or a bullet ending with a full stop
  NUMBER    a content slide without its slide number (bottom right)
  SOURCES   a content slide without a sources line (appendix slides are the sources)
  NOTES     a slide without speaker notes
  COVER     text on the cover other than the title and the date
  APPENDIX  an appendix slide without the light grey background
Warnings (look at them):
  EST       "Est." in a run that is not italic
  TITLE     an action title that is probably longer than 2 lines

Usage:
    py scripts/deck/check_deck.py <deck.pptx> [--slides 4,10] [--json]
Exit code 0 when there are no errors, 1 otherwise.
"""
import argparse
import json
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

from pptx import Presentation
from pptx.util import Emu

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deck_kit import FONT, MIN_PT, PALETTE  # noqa: E402

ALLOWED = {v.upper() for v in PALETTE.values()}
UNIT_WORDS = re.compile(r"\b(billion|million|trillion|bn|mn)\b", re.I)
SOURCES_RE = re.compile(r"^\s*Sources?\s*:", re.I)
TITLE_CHARS_2_LINES = 190  # 20pt bold over 11.9 in: about 95 characters a line


def inches(v):
    return Emu(v).inches if v is not None else 0


def slide_texts(slide):
    """(shape, paragraph text, runs) for every paragraph, including table cells."""
    for sh in slide.shapes:
        if sh.has_text_frame:
            for p in sh.text_frame.paragraphs:
                yield sh, p
        if sh.has_table:
            for row in sh.table.rows:
                for cell in row.cells:
                    for p in cell.text_frame.paragraphs:
                        yield sh, p


def check(path, only=None):
    prs = Presentation(path)
    issues = []

    def add(level, code, slide_no, msg):
        if only is None or slide_no in only or slide_no == 0:
            issues.append({"level": level, "code": code, "slide": slide_no, "msg": msg})

    # ---- XML-level checks: fonts, sizes, colours (slides, charts, theme)
    z = zipfile.ZipFile(path)
    slide_files = {}
    for i, s in enumerate(prs.slides, 1):
        slide_files[s.part.partname.lstrip("/")] = i
        for rel in s.part.rels.values():
            if "chart" in rel.reltype:
                slide_files[rel.target_part.partname.lstrip("/")] = i
    for name, no in sorted(slide_files.items(), key=lambda x: x[1]):
        xml = z.read(name).decode("utf-8")
        fonts = set(re.findall(r'<a:latin typeface="([^"+][^"]*)"', xml)) - {FONT}
        if fonts:
            add("error", "FONT", no, f"font(s) {sorted(fonts)} in {name.split('/')[-1]}")
        small = sorted({int(s) / 100 for s in re.findall(r'<a:(?:rPr|defRPr|endParaRPr)[^>]*\bsz="(\d+)"', xml)
                        if int(s) < MIN_PT * 100})
        if small:
            add("error", "SIZE", no, f"text below {MIN_PT}pt: {small} in {name.split('/')[-1]}")
        bad = defaultdict(int)
        for c in re.findall(r'<a:srgbClr val="([0-9A-Fa-f]{6})"', xml):
            if c.upper() not in ALLOWED:
                bad[c.upper()] += 1
        if bad:
            add("error", "COLOUR", no, "colours outside the palette: "
                + ", ".join(f"#{c} x{n}" for c, n in sorted(bad.items(), key=lambda x: -x[1])))
    theme = z.read("ppt/theme/theme1.xml").decode("utf-8")
    tf = set(re.findall(r'<a:(?:major|minor)Font><a:latin typeface="([^"]*)"', theme)) - {FONT}
    if tf:
        add("error", "FONT", 0, f"theme font(s) {sorted(tf)} (runs with no font use these)")

    # ---- slide-level checks
    n_slides = len(prs.slides)
    for i, slide in enumerate(prs.slides, 1):
        if only is not None and i not in only:
            continue
        texts = [(sh, p.text) for sh, p in slide_texts(slide)]
        alltext = " ".join(t for _, t in texts)
        tracker = next((t for _, t in texts if t.strip()), "")
        if "—" in alltext:
            add("error", "EMDASH", i, "em dash in slide text")
        for m in UNIT_WORDS.finditer(alltext):
            add("error", "UNITS", i, f"'{m.group(0)}' in '...{alltext[max(0, m.start() - 30):m.end()]}'")
        notes = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
        if not notes:
            add("error", "NOTES", i, "no speaker notes")
        if i == 1:  # cover: title and date only
            words = [t for _, t in texts if t.strip()]
            if len(words) > 2:
                add("error", "COVER", i, f"cover has {len(words)} text items (title and date only): {words[:4]}")
            continue
        # slide number bottom right
        nums = [sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip() == str(i)
                and inches(sh.left) > 10.5 and inches(sh.top) > 6.4]
        if not nums:
            add("error", "NUMBER", i, f"no slide number {i} at the bottom right")
        appendix = tracker.upper().startswith("APPENDIX")
        if not appendix and not any(SOURCES_RE.match(t) for _, t in texts):
            add("error", "SOURCES", i, "no sources line")
        if appendix:
            bg = slide.background.fill
            col = str(bg.fore_color.rgb) if bg.type == 1 else None
            if col != PALETTE["appendix_bg"]:
                add("error", "APPENDIX", i, f"appendix background is {col}, not #{PALETTE['appendix_bg']}")
        # So what box: text inside the navy box on the right
        box = next((sh for sh in slide.shapes if sh.shape_type == 1 and inches(sh.left) > 9.0
                    and inches(sh.width) > 2.0 and _fill(sh) == PALETTE["navy"]), None)
        for sh, p in slide_texts(slide):
            t = p.text.strip()
            if not t:
                continue
            in_box = box is not None and inches(sh.left) >= inches(box.left) - 0.01 and \
                inches(sh.top) >= inches(box.top) - 0.01 and t != "So what"
            bullet = p._p.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}buChar") is not None \
                or t.startswith(("•", "- "))
            if (in_box or bullet) and t.endswith(".") and not t.endswith(("Est.", "etc.", "Ltd.", "Inc.")):
                add("error", "FULLSTOP", i, f"{'So what' if in_box else 'bullet'} ends with a full stop: '{t[-60:]}'")
            if SOURCES_RE.match(t) or appendix:  # "2026-28 = Est." in a sources line is a label
                continue
            for r in p.runs:
                if "Est." in r.text and not r.font.italic:
                    add("warning", "EST", i, f"'Est.' not italic in '{r.text.strip()[:60]}'")
        title = texts[1][1] if len(texts) > 1 else ""
        if len(title) > TITLE_CHARS_2_LINES:
            add("warning", "TITLE", i, f"action title is {len(title)} characters, probably more than 2 lines")
    return n_slides, issues


def _fill(shape):
    try:
        return str(shape.fill.fore_color.rgb) if shape.fill.type == 1 else None
    except Exception:
        return None


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Pre-publish checks for a market report deck.")
    ap.add_argument("deck")
    ap.add_argument("--slides", help="only these slides, e.g. 4,10")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    only = {int(x) for x in args.slides.split(",")} if args.slides else None
    n, issues = check(args.deck, only)
    errors = [x for x in issues if x["level"] == "error"]
    if args.json:
        print(json.dumps({"slides": n, "issues": issues}, indent=1))
    else:
        for x in issues:
            where = f"slide {x['slide']}" if x["slide"] else "deck"
            print(f"{x['level'].upper():7} {x['code']:9} {where:9} {x['msg']}")
        by_code = defaultdict(int)
        for x in errors:
            by_code[x["code"]] += 1
        print(f"Check {Path(args.deck).name}: {n} slides, {len(errors)} errors "
              f"({', '.join(f'{c} {k}' for c, k in sorted(by_code.items())) or 'none'}), "
              f"{len(issues) - len(errors)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
