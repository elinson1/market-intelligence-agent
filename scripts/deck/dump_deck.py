"""
dump_deck.py - read-only view of a deck for review (the checker agent uses it).

For every slide: each shape with its position and size in inches, its text (tables
cell by cell), and two layout flags:
  OFFSLIDE  the shape reaches past the slide's edge
  OVERLAP   two shapes that both carry text cover each other by more than 0.05 in
            in both directions (boxes that only touch, such as the two lines of a
            chart title block, are not flagged; a text box on a shape with no text,
            such as a card or the So what box, is not an overlap)
  ONCHART   a text box on a chart: often a deliberate label (CAGR arrows, a doughnut's
            centre value), so look at the rendered preview before calling it a problem
Flags are candidates: confirm each on the rendered preview. It never changes the file.

Usage:
    py scripts/deck/dump_deck.py <deck.pptx> [--slides 4,10] [--json] [--flags-only]
Exit code 0 (it reports; it does not judge). 2 if the file cannot be read.
"""
import argparse
import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.util import Emu

EDGE_TOL = 0.01      # inches past the edge still counted as on the slide (rounding)
OVERLAP_MIN = 0.05   # inches shared in both directions before two shapes overlap


def inches(v):
    return round(Emu(v).inches, 2) if v is not None else 0.0


def shape_text(sh):
    if sh.has_text_frame:
        return " / ".join(p.text.strip() for p in sh.text_frame.paragraphs if p.text.strip())
    if getattr(sh, "has_table", False) and sh.has_table:
        rows = []
        for r in sh.table.rows:
            rows.append(" | ".join(c.text_frame.text.strip().replace("\n", " ") for c in r.cells))
        return " // ".join(rows)
    if getattr(sh, "has_chart", False) and sh.has_chart:
        ch = sh.chart
        try:
            cats = list(ch.plots[0].categories) if ch.plots else []
            series = [s.name for p in ch.plots for s in p.series]
        except Exception:
            cats, series = [], []
        return f"[chart: series {series}; categories {[str(c) for c in cats]}]"
    return ""


def shapes_of(slide):
    out = []
    for i, sh in enumerate(slide.shapes, 1):
        x, y, w, h = inches(sh.left), inches(sh.top), inches(sh.width), inches(sh.height)
        text = shape_text(sh)
        out.append({"n": i, "name": sh.name, "kind": str(sh.shape_type).split(".")[-1].split(" ")[0],
                    "x": x, "y": y, "w": w, "h": h, "text": text,
                    "has_text": bool(text) and not text.startswith("[chart"), "is_chart": text.startswith("[chart")})
    return out


def overlap(a, b):
    """(dx, dy): how far the two boxes cover each other, in inches (0 if apart)."""
    dx = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    dy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return (dx, dy) if dx > 0 and dy > 0 else (0.0, 0.0)


def flags_for(shapes, sw, sh_):
    flags = []
    for s in shapes:
        if s["x"] < -EDGE_TOL or s["y"] < -EDGE_TOL or s["x"] + s["w"] > sw + EDGE_TOL \
                or s["y"] + s["h"] > sh_ + EDGE_TOL:
            flags.append({"code": "OFFSLIDE", "shapes": [s["n"]],
                          "msg": f"shape {s['n']} '{s['name']}' at ({s['x']}, {s['y']}) size {s['w']} x {s['h']} "
                                 f"reaches past the {sw} x {sh_} slide"})
    texty = [s for s in shapes if s["has_text"] or s["is_chart"]]
    for i, a in enumerate(texty):
        for b in texty[i + 1:]:
            dx, dy = overlap(a, b)
            if dx <= OVERLAP_MIN or dy <= OVERLAP_MIN:
                continue
            code = "ONCHART" if a["is_chart"] or b["is_chart"] else "OVERLAP"
            flags.append({"code": code, "shapes": [a["n"], b["n"]],
                          "msg": f"shapes {a['n']} '{a['text'][:40]}' and {b['n']} '{b['text'][:40]}' "
                                 f"cover each other {dx:.2f} x {dy:.2f} in"})
    return flags


def dump(path, only=None):
    prs = Presentation(path)
    sw, sh_ = inches(prs.slide_width), inches(prs.slide_height)
    slides = []
    for i, slide in enumerate(prs.slides, 1):
        if only and i not in only:
            continue
        shapes = shapes_of(slide)
        notes = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
        slides.append({"slide": i, "shapes": shapes, "flags": flags_for(shapes, sw, sh_), "notes": notes})
    return {"file": str(path), "slide_size": [sw, sh_], "slides": slides}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Read-only dump of a deck: text, positions, layout flags.")
    ap.add_argument("deck")
    ap.add_argument("--slides", help="only these slides, e.g. 4,10")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--flags-only", action="store_true", help="only the layout flags")
    a = ap.parse_args()
    try:
        only = {int(x) for x in a.slides.split(",")} if a.slides else None
        d = dump(a.deck, only)
    except Exception as exc:  # unreadable file: say so, change nothing
        print(f"ERROR: cannot read {a.deck}: {exc}")
        return 2
    if a.json:
        print(json.dumps(d, indent=1, ensure_ascii=False))
        return 0
    n_flags = 0
    print(f"{Path(a.deck).name}: slide {d['slide_size'][0]} x {d['slide_size'][1]} in")
    for s in d["slides"]:
        n_flags += len(s["flags"])
        if a.flags_only and not s["flags"]:
            continue
        print(f"\n=== Slide {s['slide']} ({len(s['shapes'])} shapes, {len(s['flags'])} flags)")
        if not a.flags_only:
            for x in s["shapes"]:
                t = f"  {x['text'][:160]}" if x["text"] else ""
                print(f"  {x['n']:>2} {x['kind'][:12]:12} x{x['x']:5.2f} y{x['y']:5.2f} w{x['w']:5.2f} h{x['h']:5.2f}{t}")
            if s["notes"]:
                print(f"  notes: {s['notes'][:300]}")
        for f in s["flags"]:
            print(f"  {f['code']}: {f['msg']}")
    print(f"\n{len(d['slides'])} slides, {n_flags} layout flags")
    return 0


if __name__ == "__main__":
    sys.exit(main())
