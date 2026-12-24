"""Offline test of `history.py covered`: the list of stories in earlier digests that
digest.md uses to spot repeats with different headlines.

Checks: each story's own sentence with source and flags removed (brackets that are
part of the fact stay), Deck impact and the run note left out, only the last 4
digests before the end of the week, a digest dated today skipped, and a no-record
test digest (in digests/test/, or left in digests/ by an older test run) never
counts as covered.
Uses made-up digests in a temporary folder.

Usage:  py scripts/tests/test_covered.py
Exit code 0 if every check passes, 1 otherwise.
"""
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import history  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

checks = []


def check(name, good):
    checks.append((name, bool(good)))


S = history.story_sentence
check("source removed", S("Big-five Q3 profit fell 6% (Globes)") == "Big-five Q3 profit fell 6%")
check("source and flag removed",
      S("Migdal to provide NIS 200M of credit (TheMarker (unverified, headline only))")
      == "Migdal to provide NIS 200M of credit")
check("two sources removed",
      S("Banks fear sanctions (Haaretz (paywalled, unverified); Globes (unverified, headline only))")
      == "Banks fear sanctions")
check("fact bracket at the end stays", S("Mizrahi Q3: ROE 15% (from 17.6%)") == "Mizrahi Q3: ROE 15% (from 17.6%)")
check("fact bracket in the middle stays",
      S("Index up 0.6% (three-month average, August to October), above trend")
      == "Index up 0.6% (three-month average, August to October), above trend")
check("Update: prefix removed", S("Update: Revolut licence confirmed (Calcalist)") == "Revolut licence confirmed")


def digest(top, also, deck):
    li = lambda t: f"<li>{t}</li>"  # noqa: E731
    return ("<html><body>"
            "<div>Top news</div><ul>" + "".join(li(t) for t in top) + "</ul>"
            "<div>Also worth knowing</div><ul>" + "".join(li(t) for t in also) + "</ul>"
            "<div>Deck impact</div><ul>" + "".join(li(t) for t in deck) + "</ul>"
            "<div>Run note</div><p>Stories considered: 10</p></body></html>")


tmp = Path(tempfile.mkdtemp(prefix="covered_"))
ddir = tmp / "markets" / "m" / "digests"
ddir.mkdir(parents=True)
history.ROOT = tmp
dates = ["2026-11-01", "2026-11-08", "2026-11-15", "2026-11-22", "2026-11-29", "2026-12-06"]
for d in dates:
    (ddir / f"{d}_digest.html").write_text(digest(
        [f"Story A of {d}<br><i>Why it matters:</i> reason (Globes)"],
        [f"Story B of {d} (Calcalist (unverified, headline only))"],
        [f"Key players p.10: something of {d} may be affected (Globes)"]), encoding="utf-8")

# digest for the week 29 Nov to 5 Dec, built on Sun 6 Dec: earlier digests are the
# four dated before 6 Dec; the one dated 6 Dec (today, a rebuild) is skipped
got_dates, lines = history.covered_stories("m", date(2026, 11, 29), n=4, today=date(2026, 12, 6))
print("\n".join(lines))
check("last 4 digests before the end of the week", got_dates == dates[1:5])
check("digest dated today skipped", "2026-12-06" not in " ".join(lines))
check("one line per story, Top news and Also worth knowing", len(lines) == 8)
check("Top news line is the fact sentence only (no 'Why it matters')",
      "2026-11-29 | Top news | Story A of 2026-11-29" in lines)
check("Also worth knowing line without its source",
      "2026-11-29 | Also worth knowing | Story B of 2026-11-29" in lines)
check("Deck impact and run note left out", not any("Deck" in ln or "considered" in ln for ln in lines))
# no-record test digests (run_digest.py --dry-run --no-record) never count as covered
NOTE = "History: Test run: no-record (history and run state untouched)"
(ddir / "test").mkdir()
(ddir / "test" / "2026-12-01_digest.html").write_text(
    digest(["Test story in digests/test"], [], []), encoding="utf-8")
(ddir / "2026-12-02_digest.html").write_text(
    digest(["Test story left in digests"], [], []).replace("Stories considered: 10", NOTE), encoding="utf-8")
got_dates, lines = history.covered_stories("m", date(2026, 11, 29), n=4, today=date(2026, 12, 7))
check("no-record digest in digests/test/ never counts as covered",
      "2026-12-01" not in got_dates and not any("digests/test" in ln for ln in lines))
check("no-record digest left in digests/ never counts as covered",
      "2026-12-02" not in got_dates and not any("left in digests" in ln for ln in lines))
check("real digests still the last 4 before the end of the week", got_dates == dates[1:5])
check("is_test_digest: test folder and no-record note yes, real digest no",
      history.is_test_digest(ddir / "test" / "2026-12-01_digest.html")
      and history.is_test_digest(ddir / "2026-12-02_digest.html")
      and not history.is_test_digest(ddir / "2026-11-29_digest.html"))
got_dates, lines = history.covered_stories("m", date(2026, 10, 25), n=4, today=date(2026, 11, 1))
check("no earlier digest: empty list", got_dates == [] and lines == [])
shutil.rmtree(tmp, ignore_errors=True)

print("=== Covered-stories test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
