"""
render_previews.py - renders deck slides to PNG with PowerPoint (opened read-only,
no window), for checking slides and showing them to Michael.

Usage:
    py scripts/deck/render_previews.py <deck.pptx> --out <folder> [--slides 4,10] [--width 1600]
Writes <folder>/slide<N>.png. Needs PowerPoint on this PC (pywin32).
"""
import argparse
import sys
from pathlib import Path


def render(deck, out, slides=None, width=1600):
    import pythoncom
    import win32com.client
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    pythoncom.CoInitialize()
    app = win32com.client.DispatchEx("PowerPoint.Application")
    written = []
    try:
        pres = app.Presentations.Open(str(Path(deck).resolve()), True, False, False)  # read-only, no window
        try:
            n = pres.Slides.Count
            for i in slides or range(1, n + 1):
                if 1 <= i <= n:
                    path = out / f"slide{i}.png"
                    pres.Slides.Item(i).Export(str(path.resolve()), "PNG", width, int(width * 9 / 16))
                    written.append(path)
        finally:
            pres.Close()
    finally:
        app.Quit()
        pythoncom.CoUninitialize()
    return written


def main():
    ap = argparse.ArgumentParser(description="Render deck slides to PNG with PowerPoint.")
    ap.add_argument("deck")
    ap.add_argument("--out", required=True)
    ap.add_argument("--slides", help="e.g. 4,10 (default: all)")
    ap.add_argument("--width", type=int, default=1600)
    args = ap.parse_args()
    slides = [int(x) for x in args.slides.split(",")] if args.slides else None
    for p in render(args.deck, args.out, slides, args.width):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
