"""
source_text.py - read-only view of the saved source copies (markets/<id>/deck/work/sources/).
The checker uses it when WebFetch cannot read a page. It never writes anything.

  list  py scripts/deck/source_text.py list --market <id>
        every file in sources.json with its kind, source, URL and whether its SHA-256 still
        matches; files in the folder that are not listed
  page  py scripts/deck/source_text.py page --market <id> --file <name> --page 84 [--table]
        the text of one PDF page (-layout; --table for number tables), or the whole text of a
        CSV / text copy; checks the SHA-256 first
  find  py scripts/deck/source_text.py find --market <id> --file <name> --quote "<text>" [--page 84]
        whether the quote is on that page (or which pages hold it), after the normalising in
        source_kit.py; "matched after swap" when it matches only once a number and its unit
        are put back in reading order (look at the page itself); if not found, the closest
        line on the page. Exit 0 found, 1 not found

Exit code 2 for errors (file not listed, SHA-256 differs, no such page, no pdftotext).
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import source_kit as sk  # noqa: E402

ROOT = HERE.parent.parent


def checked(market, name):
    sdir = sk.sources_dir(ROOT, market)
    name, e = sk.entry_for(sdir, name)
    prob = sk.verify_entry(sdir, name, e)
    if prob:
        raise sk.SourceError(prob)
    return sdir / name, e


def cmd_list(market):
    sdir = sk.sources_dir(ROOT, market)
    man = sk.load_manifest(sdir)
    bad = 0
    for name, e in sorted(man["files"].items()):
        prob = sk.verify_entry(sdir, name, e)
        bad += bool(prob)
        extra = f" | filter: {e['filter']} ({e.get('rows')} rows of {e.get('full_size')} bytes)" if e.get("filter") else ""
        print(f"{'CHANGED' if prob else 'ok':7} {name} | {e['kind']} | {e.get('source')} | {e.get('url')} | "
              f"sha256 {e['sha256'][:16]}...{extra}")
    listed = set(man["files"]) | {sk.MANIFEST}
    for p in sorted(sdir.glob("*")) if sdir.exists() else []:
        if p.is_file() and p.name not in listed:
            print(f"NOTLISTED {p.name}")
    return 2 if bad else 0


def cmd_page(market, name, page, table):
    path, e = checked(market, name)
    print(f"=== {path.name} ({e['kind']}, sha256 ok){f', page {page}' if page else ''}{' [table]' if table else ''}")
    print(sk.page_text(path, page, table))
    return 0


def cmd_find(market, name, quote, page=None):
    path, e = checked(market, name)
    pages = [page] if page or not sk.is_pdf(path) else range(1, sk.page_count(path) + 1)
    kinds = {p: sk.match_kind(sk.page_text(path, p), quote) for p in pages}
    hits = [p for p, k_ in kinds.items() if k_]
    if hits:
        where = f"page {', '.join(str(h) for h in hits)}" if sk.is_pdf(path) else "the file"
        swapped = [p for p in hits if kinds[p] == sk.AFTER_SWAP]
        note = (" - matched after swap (a number and its unit put back in reading order): look at "
                f"{'page ' + ', '.join(str(p) for p in swapped) if sk.is_pdf(path) else 'the file'} yourself"
                if swapped else "")
        print(f"FOUND on {where} of {path.name} (sha256 ok){note}")
        return 0
    if page or not sk.is_pdf(path):
        ratio, line = sk.closest_line(sk.page_text(path, page), quote)
        print(f"NOT FOUND on {'page ' + str(page) if page else 'the file'} of {path.name}. "
              f"Closest line ({ratio:.0%} alike): {line}")
    else:
        print(f"NOT FOUND on any of the {len(pages)} pages of {path.name}")
    return 1


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Read-only view of saved source copies")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("list", "page", "find"):
        sp = sub.add_parser(n)
        sp.add_argument("--market", required=True)
        if n != "list":
            sp.add_argument("--file", required=True)
            sp.add_argument("--page", type=int)
        if n == "page":
            sp.add_argument("--table", action="store_true")
        if n == "find":
            sp.add_argument("--quote", required=True)
    a = ap.parse_args()
    try:
        if a.cmd == "list":
            return cmd_list(a.market)
        if a.cmd == "page":
            return cmd_page(a.market, a.file, a.page, a.table)
        return cmd_find(a.market, a.file, a.quote, a.page)
    except sk.SourceError as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
