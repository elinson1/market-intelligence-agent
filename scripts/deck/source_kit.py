"""
source_kit.py - saved copies of deck sources and the quotes facts rely on.

Each market keeps the sources its deck relies on in markets/<id>/deck/work/sources/,
listed in sources.json (file, kind, url, source name, fetched date, SHA-256, size; for an
extract also the filter and the full download's SHA-256). save_source.py writes there;
source_text.py and build_deck.py check-facts only read.

Page text comes from pdftotext (xpdf, installed with Git for Windows): -layout for
sentences (Hebrew comes out in reading order), -table for number tables (columns line
up, but Hebrew phrase order can be scrambled). Direction-control characters are removed.

Quote matching (normalise()): a quote is found when its words and numbers appear on the
page as the same sequence of tokens, after the same normalising on both sides:
  - direction controls removed
  - a number in brackets is a negative: "(25,295)", "))25,295" and ")25,295(" all
    become "-25,295" (mirrored brackets in right-to-left text); the sign must match
  - other brackets become spaces
  - digits are split from Hebrew letters (".19כך" -> ".19 כך")
  - punctuation . , : ; - " ' ״ ׳ is removed where it touches a Hebrew letter or a
    bracket, and at the edge of a word or number; it is never removed inside a number
    ("16.931", "6,700", "2021-2024" stay as they are) and a minus sign before a number
    stays
  - spaces collapsed
  - inside Hebrew text, a number and its Latin unit come out of pdftotext reversed
    ("כ GW 14-לפי" for "כ-14 GW לפי", "MW 4,316" for "4,316 MW"): a Latin word
    followed by a number, right after a Hebrew word, is put back as number then word.
    match_kind() tells "matched" (as extracted) from "matched after swap" (only with
    that reordering), so a reader can look at such a page itself
So "35.0" never matches "350", "16.931" never matches "16,931", and "-6,700" never
matches "6,700".

A saved HTML page (.html, .htm) is read as its text: scripts and styles dropped, tags
turned into spaces, entities decoded.
"""
import hashlib
import html as htmllib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
try:
    import winconsole
    NO_WINDOW = winconsole.NO_WINDOW
except Exception:  # pragma: no cover
    NO_WINDOW = 0

MANIFEST = "sources.json"
PDFTOTEXT_PLACES = [r"C:\Program Files\Git\ucrt64\bin\pdftotext.exe", r"C:\Program Files\Git\mingw64\bin\pdftotext.exe",
                    r"C:\Program Files\Git\usr\bin\pdftotext.exe"]
BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
HEB = "\u0590-\u05ff"
NUM = r"\d[\d,]*(?:\.\d+)?"
PUNCT = ".,:;-\"'\u05f4\u05f3"


class SourceError(Exception):
    pass


# ---------------------------------------------------------------- files and manifest
def sources_dir(root, market):
    return Path(root) / "markets" / market / "deck" / "work" / "sources"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest(sdir):
    p = Path(sdir) / MANIFEST
    if not p.exists():
        return {"files": {}}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise SourceError(f"{p} cannot be read: {exc}")


def save_manifest(sdir, man):
    p = Path(sdir) / MANIFEST
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(man, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def entry_for(sdir, source_file):
    """The manifest entry of a saved copy ("sources/x.pdf" or "x.pdf")."""
    name = Path(str(source_file)).name
    man = load_manifest(sdir)
    e = man["files"].get(name)
    if e is None:
        raise SourceError(f"{name} is not in {Path(sdir).name}/{MANIFEST}")
    return name, e


def verify_entry(sdir, name, e):
    p = Path(sdir) / name
    if not p.exists():
        return f"{name}: listed in {MANIFEST} but missing"
    if sha256(p) != e["sha256"]:
        return f"{name}: SHA-256 differs from {MANIFEST} (the saved copy changed)"
    return None


# ---------------------------------------------------------------- page text
def pdftotext_path():
    found = shutil.which("pdftotext")
    if found:
        return found
    for p in PDFTOTEXT_PLACES:
        if Path(p).exists():
            return p
    return None


def _run_pdftotext(path, first=None, last=None, table=False):
    exe = pdftotext_path()
    if not exe:
        raise SourceError("pdftotext not found (it comes with Git for Windows: C:\\Program Files\\Git\\ucrt64\\bin)")
    cmd = [exe] + (["-f", str(first), "-l", str(last)] if first else []) + \
        ["-table" if table else "-layout", "-enc", "UTF-8", str(path), "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=300, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise SourceError(f"pdftotext failed on {Path(path).name}: {r.stderr.decode('utf-8', 'replace')[:300]}")
    return BIDI.sub("", r.stdout.decode("utf-8", "replace"))


_COUNT = {}


def page_count(path):
    key = (str(path), Path(path).stat().st_mtime)
    if key not in _COUNT:
        pages = _run_pdftotext(path).split("\f")
        _COUNT[key] = len(pages) - (1 if pages and not pages[-1].strip() else 0)
    return _COUNT[key]


def is_pdf(path):
    with open(path, "rb") as f:
        return f.read(5) == b"%PDF-"


def page_text(path, page=None, table=False):
    """Text of one page of a PDF (page counted from 1, as the PDF counts), or the whole
    text of a CSV / Markdown / text copy (page None or 1)."""
    path = Path(path)
    if is_pdf(path):
        if not page or int(page) < 1:
            raise SourceError(f"{path.name}: give the PDF page (counted from 1)")
        n = page_count(path)
        if int(page) > n:
            raise SourceError(f"{path.name} has {n} pages; page {page} does not exist")
        return _run_pdftotext(path, int(page), int(page), table)
    if page not in (None, 1, "1"):
        raise SourceError(f"{path.name} is not a PDF: it has no pages (leave page out or use 1)")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() in (".html", ".htm"):
        text = html_text(text)
    return BIDI.sub("", text)


def html_text(raw):
    """The visible text of an HTML page: no scripts or styles, tags as spaces, entities decoded."""
    t = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1\s*>", " ", raw)
    t = re.sub(r"(?s)<!--.*?-->", " ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr)\s*>", "\n", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return htmllib.unescape(t)


# ---------------------------------------------------------------- quote matching
NEG_RES = [re.compile(r"\(\s*(" + NUM + r")\s*\)"),          # (25,295)
           re.compile(r"\){1,2}(" + NUM + r")\(?"),             # ))25,295  )25,295(  (touching only)
           re.compile(r"\(?(" + NUM + r")\({2}")]               # 25,295((  (touching only)


def normalise(text):
    t = BIDI.sub("", text)
    for rx in NEG_RES:
        t = rx.sub(lambda m: f" -{m.group(1)} ", t)
    t = re.sub(r"[()\[\]{}]", " ", t)
    t = re.sub(f"(?<=[{HEB}])(?=\\d)|(?<=\\d)(?=[{HEB}])", " ", t)
    out = []
    for i, ch in enumerate(t):
        if ch in PUNCT:
            prev = t[i - 1] if i > 0 else " "
            nxt = t[i + 1] if i + 1 < len(t) else " "
            if prev.isdigit() and nxt.isdigit():
                out.append(ch)          # inside a number: 16.931, 6,700, 2021-2024
                continue
            if ch == "-" and nxt.isdigit() and not (prev.isalnum()):
                out.append(ch)          # a minus sign
                continue
            if re.match(f"[{HEB}]", prev) or re.match(f"[{HEB}]", nxt) or prev.isspace() or nxt.isspace() \
                    or prev.isdigit() or nxt.isdigit():
                out.append(" ")         # touches Hebrew, a bracket (now a space) or a word/number edge
                continue
        out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


LATIN_WORD = re.compile(r"[A-Za-z]+")
NUMBER_TOKEN = re.compile(r"-?" + NUM + r"%?")
HEB_CHAR = re.compile(f"[{HEB}]")


def tokens(text, swap=True):
    t = normalise(text).split(" ") if normalise(text) else []
    if swap:  # a Latin unit before its number right after a Hebrew word: put back as number, unit
        for i in range(1, len(t) - 1):
            if LATIN_WORD.fullmatch(t[i]) and NUMBER_TOKEN.fullmatch(t[i + 1]) and HEB_CHAR.search(t[i - 1]):
                t[i], t[i + 1] = t[i + 1], t[i]
    return t


def _contiguous(q, t):
    if not q:
        return False
    n = len(q)
    return any(tok == q[0] and t[i:i + n] == q for i, tok in enumerate(t))


MATCHED, AFTER_SWAP = "matched", "matched after swap"


def match_kind(text, quote):
    """"matched" (tokens as extracted), "matched after swap" (only once a number and its
    Latin unit are put back in reading order inside Hebrew text), or None."""
    if _contiguous(tokens(quote, swap=False), tokens(text, swap=False)):
        return MATCHED
    if _contiguous(tokens(quote), tokens(text)):
        return AFTER_SWAP
    return None


def find_quote(text, quote):
    """True if the quote's tokens appear in the text as a contiguous sequence."""
    return match_kind(text, quote) is not None


def closest_line(text, quote):
    """(ratio, line) of the page line most like the quote, to show when it is not found."""
    nq = normalise(quote)
    best = (0.0, "")
    for line in text.splitlines():
        nl = normalise(line)
        if not nl:
            continue
        r = SequenceMatcher(None, nq, nl).ratio()
        if r > best[0]:
            best = (r, line.strip())
    return best
