"""
build_digest.py - turns the digest draft into the final HTML, filling in every
link from this week's news file so no link is ever typed by hand, and the
date range so the title always shows exactly the week covered.

In the draft, write each source link as a marker:
    [[Source name|start of the item's title as it appears in the CSV]]
e.g.  [[Globes|Major banks' aggregate third quarter profit]]
and write the covered dates as  [[DATE_RANGE]]  (under the title, and in <title>).

Links: the script finds the one CSV row whose title starts with that text and
replaces the marker with <a href="that row's link">Source name</a>. A marker that
matches no row, or more than one, stops the build with an error (make the prefix
longer).

Date range: by default the week of the news file, Sunday to Saturday (from the
config's week_start), e.g. "22 to 28 November 2026". Every linked item must be
dated inside that range, or the build stops, so the title never claims a week
the digest does not cover. --from/--to override the range for a one-off digest
(the 2026-11-24 transition digest covered 17 to 24 November).

Usage:
    py scripts/build_digest.py --market israeli-credit --date 2026-11-28
        reads   markets/<id>/digests/<date>_draft.html
        writes  markets/<id>/digests/<date>_digest.html
                markets/<id>/digests/<date>_included.txt  (links used, one per line)
    In a --no-record test run (MARKET_AGENT_NO_RECORD=1, set by run_digest.py) or
    with --test, all three files are in markets/<id>/digests/test/ instead, so a
    test digest nobody received never counts as an earlier digest.
Optional:
    --week YYYY-MM-DD   week start date, to use another week's news file
                        (default: the week that contains --date)
    --from YYYY-MM-DD --to YYYY-MM-DD   covered range, for a one-off digest only

New releases needs a page that was opened in full. An item left in New releases
with an unverified flag (paywalled, headline only, snippet only, unverified) is
moved to the end of Also worth knowing as one line: its first line, then its
source and flags; the "Takeaway:" line is dropped. A run-note line says so;
verify would otherwise fail the whole run on it. The draft is not changed.
"""

import argparse
import csv
import html
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_news import ROOT, load_config, week_start_date  # noqa: E402

MARKER = re.compile(r"\[\[([^|\]]+)\|([^\]]+)\]\]")
DATE_MARKER = "[[DATE_RANGE]]"
LINK_STYLE = "color:#1F4E8C;text-decoration:underline"
# the same flags as history.py verify's UNVERIFIED_FLAG
UNVERIFIED_FLAG = re.compile(r"\bunverified\b|headline only|snippet only|paywalled", re.I)
SECTION_HEAD = r"(<(div|p|h[1-6]|td|span)\b[^>]*>)\s*{name}\s*</\2>"
# a bracketed group kept when an item's second line is dropped: a source link or a weak-data flag
KEEP_GROUP = re.compile(r"<a\s|\bunverified\b|headline only|snippet only|paywalled|single source|"
                        r"own claim|own forecast|analyst estimate|\babroad\b|reliability|\bEst\.", re.I)
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


def format_range(start: date, end: date) -> str:
    """22 to 28 November 2026 / 29 November to 5 December 2026 /
    27 December 2026 to 2 January 2027"""
    if start.year != end.year:
        return (f"{start.day} {MONTHS[start.month - 1]} {start.year} to "
                f"{end.day} {MONTHS[end.month - 1]} {end.year}")
    if start.month != end.month:
        return f"{start.day} {MONTHS[start.month - 1]} to {end.day} {MONTHS[end.month - 1]} {end.year}"
    return f"{start.day} to {end.day} {MONTHS[end.month - 1]} {end.year}"


def section(text, name):
    """(start of the heading, end of the heading, <ul> match after it) or None."""
    h = re.search(SECTION_HEAD.format(name=re.escape(name)), text, re.I)
    if not h:
        return None
    ul = re.compile(r"<ul\b[^>]*>(.*?)</ul>", re.S | re.I).search(text, h.end())
    nxt = re.search(r">\s*(?:Top news|New releases|Also worth knowing|Deck impact|Run note)\s*<",
                    text[h.end():], re.I)
    if ul and nxt and ul.start() > h.end() + nxt.start():
        ul = None  # the next list belongs to a later section
    return h.start(), h.end(), ul


def trailing_groups(s):
    """The bracketed groups at the end of s that hold a source link or a flag, e.g.
    ' (company's own forecast) (<a ...>Bizportal</a>)'; stops at any other text."""
    groups, end = [], len(s.rstrip())
    while end and s[end - 1] == ")":
        depth, i = 0, end - 1
        while i >= 0:
            depth += {")": 1, "(": -1}.get(s[i], 0)
            if depth == 0:
                break
            i -= 1
        if i < 0 or not KEEP_GROUP.search(s[i:end]):
            break
        groups.insert(0, s[i:end])
        end = len(s[:i].rstrip())
    return " ".join(groups)


def one_line(item):
    """A New releases item as one Also worth knowing line: the first line, then the
    source and flag groups from the end; the Takeaway line is dropped. Keeps the
    unverified flag even if it was only in the dropped text."""
    m = re.match(r"(<li\b[^>]*>)(.*?)<br\s*/?>(.*)</li>(\s*)$", item, re.S | re.I)
    if not m:
        return item
    head, first, rest, tail = m.groups()
    keep = trailing_groups(rest)
    line = first.rstrip()
    if keep:
        line += " " + keep
    flag = UNVERIFIED_FLAG.search(re.sub(r"<[^>]+>", " ", html.unescape(item)))
    if flag and not UNVERIFIED_FLAG.search(re.sub(r"<[^>]+>", " ", html.unescape(line))):
        line += f" ({flag.group(0)})"
    return f"{head}{line}</li>{tail}"


def move_unverified_releases(text):
    """Moves New releases items flagged unverified to Also worth knowing.
    Returns (text, [short titles moved])."""
    nr = section(text, "New releases")
    if not nr or not nr[2]:
        return text, []
    ul = nr[2]
    items = re.findall(r"<li\b[^>]*>.*?</li>\s*", ul.group(1), re.S | re.I)
    if any("<ul" in i.lower() for i in items):
        return text, []  # nested lists: leave it to verify
    plain = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(i))).strip() for i in items]
    move = [i for i, p in zip(items, plain) if UNVERIFIED_FLAG.search(p)]
    if not move:
        return text, []
    keep = [i for i in items if i not in move]
    names = [re.split(r"(?<=[a-z0-9%])[;:,(]", p)[0][:80].strip()
             for i, p in zip(items, plain) if i in move]
    move_lines = [one_line(i) for i in move]
    if keep:
        new_ul = ul.group(0).replace(ul.group(1), "\n" + "".join(keep))
        text = text[:ul.start()] + new_ul + text[ul.end():]
    else:  # nothing left: drop the New releases heading and its list
        text = text[:nr[0]] + text[ul.end():]
    aw = section(text, "Also worth knowing")
    if aw and aw[2]:
        end = aw[2].end() - len("</ul>")
        text = text[:end] + "".join(move_lines) + text[end:]
    else:  # no Also worth knowing section yet: add one before the Deck impact or Run note heading
        head_tag = re.search(SECTION_HEAD.format(name="(?:Top news|New releases|Run note)"), text, re.I)
        tag = head_tag.group(1) if head_tag else "<div>"
        after = section(text, "Deck impact") or section(text, "Run note")
        pos = after[0] if after else len(text)
        close = re.match(r"<(\w+)", tag).group(1)
        block = (f"{tag}Also worth knowing</{close}>\n"
                 '<ul style="margin:8px 0 0 0;padding-left:20px">\n' + "".join(move_lines) + "</ul>\n")
        text = text[:pos] + block + text[pos:]
    rn = section(text, "Run note")
    if rn:
        ps = list(re.finditer(r"<p\b[^>]*>.*?</p>", text[rn[1]:], re.S | re.I))
        style = re.match(r"<p\b[^>]*>", ps[0].group(0)).group(0) if ps else "<p>"
        hist = next((p for p in ps if re.search(r">\s*History:", p.group(0))), None)
        pos = rn[1] + (hist.start() if hist else (ps[-1].end() if ps else 0))
        line = (f"{style}Moved from New releases to Also worth knowing (only a paywalled or "
                f"unverified source): {html.escape('; '.join(names))}</p>\n")
        text = text[:pos] + line + text[pos:]
    return text, names


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Fill digest links and date range from this week's news file.")
    ap.add_argument("--market", required=True)
    ap.add_argument("--date", required=True, help="digest date YYYY-MM-DD")
    ap.add_argument("--week", help="week start date YYYY-MM-DD (default: the week containing --date)")
    ap.add_argument("--from", dest="range_from", help="covered range start YYYY-MM-DD (one-off digests only)")
    ap.add_argument("--to", dest="range_to", help="covered range end YYYY-MM-DD (one-off digests only)")
    ap.add_argument("--test", action="store_true",
                    help="test digest: read and write in digests/test/ (also when MARKET_AGENT_NO_RECORD=1)")
    args = ap.parse_args()
    test = args.test or os.environ.get("MARKET_AGENT_NO_RECORD") == "1"

    cfg = load_config(args.market)
    digest_day = date.fromisoformat(args.date)
    wk = date.fromisoformat(args.week) if args.week else \
        week_start_date(digest_day, cfg.get("week_start", "monday"))
    if bool(args.range_from) != bool(args.range_to):
        print("ERROR: give both --from and --to, or neither")
        return 1
    if args.range_from:
        start, end = date.fromisoformat(args.range_from), date.fromisoformat(args.range_to)
    else:
        start, end = wk, wk + timedelta(days=6)
    if end < start:
        print("ERROR: --to is before --from")
        return 1

    mdir = ROOT / "markets" / args.market
    news_path = mdir / "news" / f"{wk:%Y-%m-%d}_news.csv"
    ddir = mdir / "digests" / "test" if test else mdir / "digests"
    draft = ddir / f"{args.date}_draft.html"
    for p in (news_path, draft):
        if not p.exists():
            print(f"ERROR: missing {p.relative_to(ROOT)}")
            return 1

    with open(news_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    used, errors = [], []

    def fill(m):
        label, prefix = m.group(1).strip(), m.group(2)
        hits = [r for r in rows if r["title"].startswith(prefix)]
        if len(hits) != 1:
            errors.append(f"marker matches {len(hits)} rows: [[{label}|{prefix}]]")
            return m.group(0)
        row = hits[0]
        row_day = date.fromisoformat(row["date"][:10])
        if not start <= row_day <= end:
            errors.append(f"item dated {row_day} is outside the covered range "
                          f"{start} to {end}: [[{label}|{prefix}]]")
        used.append(row["link"])
        return f'<a href="{html.escape(row["link"])}" style="{LINK_STYLE}">{html.escape(label)}</a>'

    text = draft.read_text(encoding="utf-8")
    if DATE_MARKER not in text:
        errors.append(f"draft has no {DATE_MARKER} marker under the title")
    text = text.replace(DATE_MARKER, format_range(start, end))
    out = MARKER.sub(fill, text)
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        print("Digest not written")
        return 1

    out, moved = move_unverified_releases(out)
    for name in moved:
        print(f"Moved to Also worth knowing (only a paywalled or unverified source): {name}")
    unique = list(dict.fromkeys(used))
    (ddir / f"{args.date}_digest.html").write_text(out, encoding="utf-8")
    (ddir / f"{args.date}_included.txt").write_text("\n".join(unique) + "\n", encoding="utf-8")
    print(f"Wrote {'test/' if test else ''}{args.date}_digest.html: {len(used)} links ({len(unique)} unique) "
          f"from {news_path.name}; covers {format_range(start, end)}; "
          f"list in {args.date}_included.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
