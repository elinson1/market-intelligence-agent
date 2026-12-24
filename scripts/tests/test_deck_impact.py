"""Test that verify keeps "no change" items out of Deck impact (change 6).

Runs history.py verify on copies of a made-up 2026-11-24 digest (week file 2026-11-22):
  1. as sent, with its "no change" BoI-rate item: verify fails and names the item
  2. that item removed: verify passes
  3. a "likely no change" item added (the 29 Nov CMISA item): verify fails
  4. a real fact with "unchanged" and "not affected" added: verify passes (only
     "no change" and "likely no change" are blocked)

Uses a temporary project with made-up data (fixture_project.py).
Usage:  py scripts/tests/test_deck_impact.py
Exit code 0 if every check passes, 1 otherwise.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from fixture_project import make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
DIGEST = ROOT / "markets" / "israeli-credit" / "digests" / "2026-11-24_digest.html"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

tmp = Path(tempfile.mkdtemp(prefix="deckimpact_"))
original = DIGEST.read_text(encoding="utf-8")
link = re.search(r'<a href="[^"]+"[^>]*>[^<]+</a>', original).group(0)
LI = '<li style="margin-bottom:8px">'


def verify(html, name):
    path = tmp / name
    path.write_text(html, encoding="utf-8")
    r = subprocess.run([sys.executable, "scripts/history.py", "verify", "--market", "israeli-credit",
                        "--week", "2026-11-22", "--digest", str(path)],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def add_deck_item(html, text):
    """Adds a bullet at the end of the Deck impact list."""
    head, tail = html.split("Deck impact</div>", 1)
    tail = tail.replace("</ul>", f"{LI}{text} ({link})</li>\n</ul>", 1)
    return head + "Deck impact</div>" + tail


checks = []
code, out = verify(original, "1_as_sent.html")
print("1:", [ln.strip() for ln in out.splitlines() if "no change" in ln])
checks.append(("1 as sent: verify fails on the 'no change' BoI-rate item",
               code == 1 and "Deck impact item says no change" in out and "BoI policy rate" in out))

without = re.sub(r'<li[^>]*>(?:(?!</li>).)*BoI policy rate(?:(?!</li>).)*</li>\s*', "", original, flags=re.S)
code, out = verify(without, "2_removed.html")
checks.append(("2 item removed: verify passes", code == 0 and "0 errors" in out))

cmisa = add_deck_item(without, "<b>Regulation p.17: CMISA circulars</b> may be affected: new amendment to "
                               "institutional investors' pay rules; it does not touch credit, so likely no change")
code, out = verify(cmisa, "3_likely_no_change.html")
checks.append(("3 'likely no change' item: verify fails", code == 1 and "says no change" in out))

legit = add_deck_item(without, "<b>Trends p.13: BoI policy rate</b> may be affected: the rate was unchanged "
                               "but two committee members voted for a cut; bank deposits were not affected")
code, out = verify(legit, "4_legit_words.html")
checks.append(("4 'unchanged' and 'not affected' in a real fact: verify passes", code == 0 and "0 errors" in out))

shutil.rmtree(tmp, ignore_errors=True)
print("=== Deck-impact test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
