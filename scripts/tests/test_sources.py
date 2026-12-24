"""Test the saved source copies: source_kit.py, save_source.py, source_text.py and
build_deck.py check-facts with source_file / page / quote.

No web, no Claude: a temporary copy of the scripts, a made-up market whose config allows
127.0.0.1 (a local file server stands in for the source's site), a two-page PDF built in
this test byte by byte (no PDF library), and pdftotext from Git for Windows.

  A. normalising and quote matching: Hebrew reading order with the pdftotext artifacts
     (direction controls, mirrored brackets, punctuation moved to the other end of a
     number, a number and its Latin unit reversed) matches the quote as written; the same
     words in English keep their order; an HTML copy is matched on its visible text; numbers keep their own punctuation and sign:
     35.0 vs 350, 16.931 vs 16,931 and -6,700 vs 6,700 do NOT match; "))6,700",
     "(6,700)" and "-6,700" match each other; the closest line is shown when not found
  B. the canned PDF: page text of page 2 only (-layout), page count, a page that does
     not exist refused, a quote found on page 2 and not on page 1
  C. save_source.py: fetch from an allowed domain (SHA-256 and size in sources.json),
     a domain not in the config refused before any download, the same file again is a
     no-op, a different file under a used name refused, register, an extract with the
     filter, columns, rows and full-file SHA-256 recorded, a filter keeping no rows
     refused, page-text kept as "not a byte copy"
  D. source_text.py: list (ok, then CHANGED after a byte changes), page, find (exit 0
     found, 1 not found with the closest line, 2 for a file not listed); it writes nothing
     (SHA-256 of every file before and after)
  E. check-facts: a fact with a saved copy and the right quote passes; a quote not on
     its page, a wrong page, a copy whose SHA-256 changed and a file not listed are
     errors; a new build (sources_required) refuses a fact without source_file; an
     older build without the flag accepts it

Usage:  py scripts/tests/test_sources.py
Exit code 0 if every check passes, 1 otherwise.
"""
import hashlib
import http.server
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[2]

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

tmp = Path(tempfile.mkdtemp(prefix="sources_"))
shutil.copytree(REAL_ROOT / "scripts", tmp / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
(tmp / "logs").mkdir()
M = "src-test"
mdir = tmp / "markets" / M
work = mdir / "deck" / "work"
sdir = work / "sources"
checks = []
sys.path.insert(0, str(tmp / "scripts" / "deck"))
sys.path.insert(0, str(tmp / "scripts"))
import source_kit as sk  # noqa: E402


def check(name, good):
    checks.append((name, bool(good)))


def run(*args):
    r = subprocess.run([sys.executable, "-X", "utf8", *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def make_pdf(pages):
    """A minimal PDF, one line of Helvetica text a page."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [" + " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages))) + f"] /Count {len(pages)} >>"]
    font_id = 3 + 2 * len(pages)
    for i, t in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({t}) Tj ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 {font_id} 0 R >> >> "
                    f"/Contents {4 + 2 * i} 0 R >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{n} 0 obj\n{o}\nendobj\n".encode("latin-1")
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return out


def tree_hash(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


PDF = make_pdf(["Installed capacity in November 2025: 7,756 MW (measured).",
                "Total renewable cost: NIS 6,133 million in 2025. Load factor 70% of connection size."])
CSV = ("Area,Year,Electricity source,Share of generation (%),Generation (TWh)\n"
       "Israel,2024,Renewables,13.806,11.1\nIsrael,2025,Renewables,16.931,13.9\n"
       "Israel,2025,Coal,20.1,16.0\nSpain,2025,Renewables,55.842,161.0\nFrance,2025,Renewables,30.0,150.0\n")


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = {"/report.pdf": PDF, "/gen.csv": CSV.encode(), "/other.pdf": make_pdf(["Something else"])}.get(self.path)
        self.send_response(200 if body else 404)
        self.end_headers()
        self.wfile.write(body or b"not found")

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"

try:
    mdir.mkdir(parents=True)
    (mdir / "config.yaml").write_text("""market_id: src-test
market_name: Source Test Market
region: {market_region: Testland, company_origin: Any}
keywords: {solar: {en: [solar power]}}
source_domains: {Test Office: [127.0.0.1]}
deck_sources: [{name: Test Office, domain: 127.0.0.1, use: data}]
""", encoding="utf-8")

    # ---------------------------------------------------------------- A
    page = (".19כך בראש ובראשונה היקפו החריג של הביקוש לחיבור חוות השרתים שהגיע לכ 27-אלף\n"
            "מו\"א )פי שלושה משיא הצריכה הלאומי ,)לעומת  40צרכני מתח עליון\n"
            "‫560,164 ))25,295 ))6,700 528,044‬\n"
            "dual use 35.0 ground 20.2; Israel 16.931 and 1,329.6")
    check("A Hebrew quote as written matches the page text with pdftotext's artifacts",
          sk.find_quote(page, "19. כך בראש ובראשונה היקפו החריג")
          and sk.find_quote(page, "שהגיע לכ-27 אלף מו\"א (פי שלושה משיא הצריכה הלאומי)"))
    check("A 35.0 vs 350 does NOT match", not sk.find_quote(page, "350") and sk.find_quote(page, "35.0"))
    check("A 16.931 vs 16,931 does NOT match", not sk.find_quote(page, "16,931") and sk.find_quote(page, "16.931"))
    check("A -6,700 vs 6,700 does NOT match (the sign must match)",
          not sk.find_quote(page, "6,700") and sk.find_quote(page, "-6,700"))
    check("A mirrored-bracket negative: '))25,295', '(25,295)' and '-25,295' match each other",
          sk.find_quote(page, "(25,295)") and sk.find_quote(page, "-25,295") and sk.normalise("))25,295") == "-25,295"
          and sk.normalise("(25,295)") == "-25,295")
    check("A numbers keep . and , inside them; a year range keeps its dash",
          sk.normalise("1,329.6 and 2021-2024.") == "1,329.6 and 2021-2024")
    heb = "תמהיל היעד: תוספת מאוזנת של כ GW 14-לפי סגמנטים\nסה\"כ הספק: MW 4,316"
    check("A a number and its unit reversed inside Hebrew match the quote in reading order",
          sk.find_quote(heb, "תמהיל היעד: תוספת מאוזנת של כ-14 GW לפי סגמנטים")
          and sk.find_quote(heb, "סה\"כ הספק: 4,316 MW"))
    check("A match_kind: 'matched after swap' for the reading-order quote, 'matched' for the quote as extracted",
          sk.match_kind(heb, "סה\"כ הספק: 4,316 MW") == sk.AFTER_SWAP
          and sk.match_kind(heb, "סה\"כ הספק: MW 4,316") == sk.MATCHED
          and sk.match_kind(page, "35.0") == sk.MATCHED and sk.match_kind(heb, "4,317 MW") is None)
    check("A ... but in English 'about 16 GW' never matches 'GW 16', and 14 GW still needs its 14",
          not sk.find_quote("approximately GW 16 is required", "approximately 16 GW is required")
          and not sk.find_quote(heb, "תוספת מאוזנת של כ-15 GW"))
    hp = tmp / "page.html"
    hp.write_text('<html><head><style>p{x:1}</style><script>var a="8.5%";</script></head><body>'
                  '<p dir="rtl">כך ששיעור הרווחיות ירד מכ-9.3% לכ-8.5%.</p><p>Q&amp;A: 20.2</p></body></html>',
                  encoding="utf-8")
    ht = sk.page_text(hp)
    check("A an HTML copy is matched on its visible text (tags, scripts, entities)",
          sk.find_quote(ht, "כך ששיעור הרווחיות ירד מכ-9.3% לכ-8.5%.") and sk.find_quote(ht, "Q&A: 20.2")
          and "var a" not in ht)
    r, line = sk.closest_line(page, "פי שלושה מהצריכה הממוצעת")
    check("A not found: the closest line is the one with 'פי שלושה'", "פי שלושה" in line and 0 < r < 1)

    # ---------------------------------------------------------------- B
    canned = tmp / "canned.pdf"
    canned.write_bytes(PDF)
    t2 = sk.page_text(canned, 2)
    check("B page text of page 2 only", "6,133" in t2 and "7,756" not in t2)
    check("B page count is 2", sk.page_count(canned) == 2)
    try:
        sk.page_text(canned, 3)
        p3 = False
    except sk.SourceError as exc:
        p3 = "has 2 pages" in str(exc)
    check("B a page that does not exist is refused", p3)
    check("B quote found on page 2, not on page 1",
          sk.find_quote(sk.page_text(canned, 2), "Total renewable cost: NIS 6,133 million in 2025")
          and not sk.find_quote(sk.page_text(canned, 1), "NIS 6,133 million"))

    # ---------------------------------------------------------------- C
    c, o = run("scripts/deck/save_source.py", "fetch", "--market", M, "--url", f"{BASE}/report.pdf",
               "--name", "report.pdf", "--source", "Test Office report")
    man = sk.load_manifest(sdir)
    e = man["files"].get("report.pdf", {})
    check("C fetch from an allowed domain: saved, SHA-256 and size in sources.json",
          c == 0 and e.get("sha256") == hashlib.sha256(PDF).hexdigest() and e.get("size") == len(PDF)
          and e.get("kind") == "pdf")
    c, o = run("scripts/deck/save_source.py", "fetch", "--market", M, "--url", "https://notallowed.example/x.pdf",
               "--name", "x.pdf", "--source", "X")
    check("C a domain not in the config is refused (nothing saved)",
          c == 1 and "not a source in the config" in o and not (sdir / "x.pdf").exists())
    c, o = run("scripts/deck/save_source.py", "fetch", "--market", M, "--url", f"{BASE}/report.pdf",
               "--name", "report.pdf", "--source", "Test Office report")
    check("C the same file again is a no-op", c == 0 and "Already saved" in o)
    c, o = run("scripts/deck/save_source.py", "fetch", "--market", M, "--url", f"{BASE}/other.pdf",
               "--name", "report.pdf", "--source", "Test Office report")
    check("C a different file under a used name is refused; the saved copy is unchanged",
          c == 1 and "another SHA-256" in o and hashlib.sha256((sdir / "report.pdf").read_bytes()).hexdigest()
          == e.get("sha256"))
    c, o = run("scripts/deck/save_source.py", "register", "--market", M, "--file", str(canned),
               "--url", f"{BASE}/report-copy.pdf", "--source", "Test Office report", "--name", "registered.pdf")
    check("C register a file already on disk", c == 0 and (sdir / "registered.pdf").exists())
    c, o = run("scripts/deck/save_source.py", "extract", "--market", M, "--url", f"{BASE}/gen.csv", "--name", "gen.csv",
               "--source", "Test generation data", "--where", "Area=Israel|Spain", "--where", "Electricity source=Renewables",
               "--columns", "Area,Year,Share of generation (%)")
    e = sk.load_manifest(sdir)["files"].get("gen.csv", {})
    kept = (sdir / "gen.csv").read_text(encoding="utf-8") if (sdir / "gen.csv").exists() else ""
    check("C extract: matching rows and columns kept; filter, rows and full-file SHA-256 recorded",
          c == 0 and e.get("rows") == 3 and "Coal" not in kept and "France" not in kept and "Generation" not in kept
          and "Electricity source in {Renewables}" in e.get("filter", "")
          and e.get("full_sha256") == hashlib.sha256(CSV.encode()).hexdigest())
    c, o = run("scripts/deck/save_source.py", "extract", "--market", M, "--url", f"{BASE}/gen.csv", "--name", "none.csv",
               "--source", "X", "--where", "Area=Nowhere")
    check("C an extract that keeps no rows is refused", c == 1 and "keeps no rows" in o)
    pt = tmp / "page.md"
    pt.write_text("Bizportal: about three times average consumption", encoding="utf-8")
    c, o = run("scripts/deck/save_source.py", "page-text", "--market", M, "--url", f"{BASE}/news", "--file", str(pt),
               "--name", "news.md", "--source", "Test news")
    e = sk.load_manifest(sdir)["files"].get("news.md", {})
    check("C page-text saved and marked as not a byte copy", c == 0 and e.get("kind") == "page_text" and "not a byte copy" in e.get("note", ""))

    # ---------------------------------------------------------------- D
    before = tree_hash(tmp / "markets")
    c, o = run("scripts/deck/source_text.py", "list", "--market", M)
    check("D list: every saved copy ok", c == 0 and o.count("ok ") >= 4 and "CHANGED" not in o)
    c, o = run("scripts/deck/source_text.py", "page", "--market", M, "--file", "report.pdf", "--page", "2")
    check("D page: page 2 text with 'sha256 ok'", c == 0 and "6,133" in o and "sha256 ok" in o)
    c, o = run("scripts/deck/source_text.py", "find", "--market", M, "--file", "report.pdf", "--quote", "7,756 MW (measured)")
    check("D find without a page: found on page 1 (exit 0)", c == 0 and "FOUND on page 1" in o)
    c, o = run("scripts/deck/source_text.py", "find", "--market", M, "--file", "report.pdf", "--page", "2",
               "--quote", "NIS 6,133 billion in 2025")
    check("D find, not found: exit 1 with the closest line", c == 1 and "NOT FOUND" in o and "Closest line" in o and "6,133" in o)
    c, o = run("scripts/deck/source_text.py", "find", "--market", M, "--file", "gen.csv", "--quote", "Israel,2025,16.931")
    check("D find in an extract (whole file)", c == 0 and "FOUND" in o)
    hn = tmp / "heb.md"
    hn.write_text("תמהיל היעד: תוספת מאוזנת של כ GW 14-לפי סגמנטים", encoding="utf-8")
    c, o = run("scripts/deck/save_source.py", "page-text", "--market", M, "--url", f"{BASE}/heb", "--file", str(hn),
               "--name", "heb.md", "--source", "Test Ministry draft")
    before = tree_hash(tmp / "markets")
    c, o = run("scripts/deck/source_text.py", "find", "--market", M, "--file", "heb.md",
               "--quote", "תוספת מאוזנת של כ-14 GW לפי סגמנטים")
    check("D find: a quote that matches only after the swap says 'matched after swap'",
          c == 0 and "FOUND" in o and "matched after swap" in o)
    c, o = run("scripts/deck/source_text.py", "page", "--market", M, "--file", "unknown.pdf", "--page", "1")
    check("D a file not in sources.json: exit 2", c == 2 and "not in" in o)
    check("D source_text.py wrote nothing (SHA-256 of every file unchanged)", tree_hash(tmp / "markets") == before)

    # ---------------------------------------------------------------- E
    def bd(*args):
        return run("scripts/deck/build_deck.py", *args, "--market", M)

    def write_facts(facts):
        (work / "facts").mkdir(parents=True, exist_ok=True)
        (work / "facts" / "size.json").write_text(json.dumps({"facts": facts, "gaps": []}), encoding="utf-8")

    def fact(**kw):
        f = {"id": "f1", "claim": "Installed capacity Nov 2025", "value": 7756, "unit": "MW", "as_of": "Nov 2025",
             "source": "Test Office report", "url": f"{BASE}/report.pdf", "opened": True, "opened_on": "2027-01-08",
             "tier": "official", "reliability": "high", "source_file": "report.pdf", "page": 1,
             "quote": "Installed capacity in November 2025: 7,756 MW"}
        f.update(kw)
        return {k_: v for k_, v in f.items() if v is not None}

    c, o = bd("init", "--title", "The Testland market", "--date", "January 2027", "--chapters", "size")
    plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    check("E a new build is marked sources_required", c == 0 and plan.get("sources_required") is True)
    write_facts([fact()])
    c, o = bd("check-facts", "--chapter", "size")
    check("E a fact with its saved copy and the right quote passes", c == 0 and "0 errors" in o)
    write_facts([fact(), fact(id="f2", source_file="heb.md", page=None, url=f"{BASE}/heb",
                          quote="תוספת מאוזנת של כ-14 GW לפי סגמנטים")])
    c, o = bd("check-facts", "--chapter", "size")
    check("E check-facts: a quote matched only after the swap passes with a NOTE 'matched after swap'",
          c == 0 and "NOTE  f2: quote matched after swap on heb.md" in o and "NOTE  f1" not in o)
    write_facts([fact(quote="Installed capacity in November 2025: 7,765 MW")])
    c, o = bd("check-facts", "--chapter", "size")
    check("E a quote not on its page is an error, with the closest line", c == 1 and "quote not found" in o and "Closest line" in o)
    write_facts([fact(page=2)])
    c, o = bd("check-facts", "--chapter", "size")
    check("E the right quote on the wrong page is an error", c == 1 and "quote not found on report.pdf p.2" in o)
    write_facts([fact(source_file="missing.pdf")])
    c, o = bd("check-facts", "--chapter", "size")
    check("E a source_file not in sources.json is an error", c == 1 and "missing.pdf is not in" in o)
    write_facts([fact(source_file=None, page=None, quote=None)])
    c, o = bd("check-facts", "--chapter", "size")
    check("E a new build refuses a fact without source_file / page / quote", c == 1 and "needs source_file" in o)
    plan.pop("sources_required")
    (work / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    c, o = bd("check-facts", "--chapter", "size")
    check("E an older build (no sources_required) accepts a fact without them", c == 0)
    write_facts([fact()])
    data = bytearray((sdir / "report.pdf").read_bytes())
    data[-10] = data[-10] ^ 1  # change one byte of the saved copy
    (sdir / "report.pdf").write_bytes(bytes(data))
    c, o = bd("check-facts", "--chapter", "size")
    c2, o2 = run("scripts/deck/source_text.py", "list", "--market", M)
    check("E a saved copy whose SHA-256 changed: check-facts error, list says CHANGED",
          c == 1 and "SHA-256 differs" in o and c2 == 2 and "CHANGED" in o2)
finally:
    srv.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)

print("=== Saved sources test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
