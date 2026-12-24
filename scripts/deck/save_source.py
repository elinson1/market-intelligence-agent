"""
save_source.py - save a source the deck relies on into markets/<id>/deck/work/sources/
and list it in sources.json with its SHA-256 (see source_kit.py). Run by the builder
during research; never by the checker.

  fetch     py scripts/deck/save_source.py fetch --market <id> --url <url> --name <file> --source "<name>"
            downloads the file as served (PDFs as downloaded); only from a domain in the
            config's source_domains or deck_sources
  register  py scripts/deck/save_source.py register --market <id> --file <path> --url <url> --source "<name>" [--name <file>]
            a file already on disk (e.g. a PDF WebFetch saved, or one already in sources/)
  extract   py scripts/deck/save_source.py extract --market <id> --url <csv url> --name <file> --source "<name>"
                --where "Area=Israel|Spain" --where "Electricity source=Renewables" [--columns "Area,Year,..."]
            streams a large CSV, keeps the matching rows (and columns), records the filter,
            the full download's SHA-256 and size, and the rows kept
  page-text py scripts/deck/save_source.py page-text --market <id> --url <url> --file <text.md> --name <file> --source "<name>"
            the text of a web page as WebFetch returned it (not a byte copy; the manifest says so)

A name already in sources.json is never overwritten: a different file gets refused (pick
a new, dated name). The same file again is a no-op.
"""
import argparse
import csv
import hashlib
import io
import shutil
import sys
import urllib.parse as up
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import source_kit as sk  # noqa: E402

ROOT = HERE.parent.parent
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) market-report-research"}


def allowed(market):
    import build_deck as bd
    bd.ROOT = ROOT
    return bd.allowed_domains(bd.load_cfg(market))


def check_domain(market, url):
    host = (up.urlsplit(url).hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    ok = allowed(market)
    if not any(host == d or host.endswith("." + d) for d in ok):
        raise sk.SourceError(f"{host} is not a source in the config (source_domains or deck_sources); "
                             f"propose adding it, never save from it unapproved")


def _add(market, name, data_path, entry):
    sdir = sk.sources_dir(ROOT, market)
    sdir.mkdir(parents=True, exist_ok=True)
    man = sk.load_manifest(sdir)
    h = sk.sha256(data_path)
    old = man["files"].get(name)
    dest = sdir / name
    if old:
        if old["sha256"] == h:
            return name, old, False
        raise sk.SourceError(f"{name} is already in sources.json with another SHA-256; save the new copy "
                             f"under a new name (e.g. with today's date)")
    if dest.exists() and Path(data_path).resolve() != dest.resolve() and sk.sha256(dest) != h:
        raise sk.SourceError(f"{dest} exists (not in sources.json) with other content; not overwriting")
    if Path(data_path).resolve() != dest.resolve():
        shutil.copyfile(data_path, dest)
    entry.update(file=name, sha256=h, size=dest.stat().st_size, saved=sk.now_iso())
    man["files"][name] = entry
    sk.save_manifest(sdir, man)
    return name, entry, True


def _download(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:
        return r.read(), r.headers.get("Content-Type", "")


def fetch(market, url, name, source):
    check_domain(market, url)
    data, ctype = _download(url)
    tmp = sk.sources_dir(ROOT, market) / (name + ".download")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(data)
    try:
        kind = "pdf" if data.startswith(b"%PDF-") else "file"
        if name.lower().endswith(".pdf") and kind != "pdf":
            raise sk.SourceError(f"{url} did not return a PDF ({ctype}); nothing saved")
        return _add(market, name, tmp, {"kind": kind, "url": url, "source": source, "fetched": str(date.today()),
                                        "content_type": ctype})
    finally:
        tmp.unlink(missing_ok=True)


def register(market, path, url, source, name=None):
    check_domain(market, url)
    p = Path(path)
    if not p.is_file():
        raise sk.SourceError(f"no file {p}")
    kind = "pdf" if sk.is_pdf(p) else "file"
    return _add(market, name or p.name, p, {"kind": kind, "url": url, "source": source,
                                            "fetched": str(date.fromtimestamp(p.stat().st_mtime))})


def parse_where(items):
    out = []
    for w in items or []:
        if "=" not in w:
            raise sk.SourceError(f"--where needs Column=value|value: {w}")
        col, vals = w.split("=", 1)
        out.append((col.strip(), set(v.strip() for v in vals.split("|"))))
    return out


def extract(market, url, name, source, where, columns=None, data=None):
    check_domain(market, url)
    if data is None:
        data, _ = _download(url)
    full_sha = hashlib.sha256(data).hexdigest()
    rdr = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    conds = parse_where(where)
    missing = [c for c, _ in conds if c not in (rdr.fieldnames or [])]
    cols = [c.strip() for c in columns.split(",")] if columns else list(rdr.fieldnames or [])
    missing += [c for c in cols if c not in (rdr.fieldnames or [])]
    if missing:
        raise sk.SourceError(f"columns not in the file: {sorted(set(missing))}; columns are {rdr.fieldnames}")
    keep = [{c: r[c] for c in cols} for r in rdr if all(r.get(c) in vals for c, vals in conds)]
    if not keep:
        raise sk.SourceError("the filter keeps no rows; nothing saved")
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    w.writerows(keep)
    tmp = sk.sources_dir(ROOT, market) / (name + ".download")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(out.getvalue().encode("utf-8"))
    try:
        flt = "; ".join(f"{c} in {{{', '.join(sorted(v))}}}" for c, v in conds) + (f"; columns {', '.join(cols)}"
                                                                                  if columns else "")
        return _add(market, name, tmp, {"kind": "extract", "url": url, "source": source, "fetched": str(date.today()),
                                        "filter": flt, "full_sha256": full_sha, "full_size": len(data),
                                        "rows": len(keep)})
    finally:
        tmp.unlink(missing_ok=True)


def page_text(market, url, path, name, source):
    check_domain(market, url)
    p = Path(path)
    body = p.read_text(encoding="utf-8")
    tmp = sk.sources_dir(ROOT, market) / (name + ".download")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(f"<!-- Page text as WebFetch returned it, not a byte copy. url: {url} saved: {date.today()} -->\n\n"
                   + body, encoding="utf-8")
    try:
        return _add(market, name, tmp, {"kind": "page_text", "url": url, "source": source,
                                        "fetched": str(date.today()), "note": "text as fetched, not a byte copy"})
    finally:
        tmp.unlink(missing_ok=True)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Save a deck source with its SHA-256")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("fetch", "register", "extract", "page-text"):
        sp = sub.add_parser(n)
        sp.add_argument("--market", required=True)
        sp.add_argument("--url", required=True)
        sp.add_argument("--source", required=True, help="source name, as in the facts")
        sp.add_argument("--name", required=(n != "register"), help="file name in sources/")
        if n in ("register", "page-text"):
            sp.add_argument("--file", required=True)
        if n == "extract":
            sp.add_argument("--where", action="append", required=True)
            sp.add_argument("--columns")
    a = ap.parse_args()
    try:
        if a.cmd == "fetch":
            name, e, new = fetch(a.market, a.url, a.name, a.source)
        elif a.cmd == "register":
            name, e, new = register(a.market, a.file, a.url, a.source, a.name)
        elif a.cmd == "extract":
            name, e, new = extract(a.market, a.url, a.name, a.source, a.where, a.columns)
        else:
            name, e, new = page_text(a.market, a.url, a.file, a.name, a.source)
        print(f"{'Saved' if new else 'Already saved'} {name}: {e['kind']}, {e['size']} bytes, sha256 {e['sha256']}"
              + (f", {e['rows']} rows ({e['filter']})" if e.get("rows") else ""))
    except (sk.SourceError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
