"""Test build_digest.py's move of unverified New releases items to Also worth knowing:
a paywalled (or otherwise unverified) New releases item must not fail the whole run.
Uses copies of a made-up renewables test digest in a temporary project (fixture_project.py).

Usage:  py scripts/tests/test_release_move.py
Exit code 0 if every check passes, 1 otherwise.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from fixture_project import make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
sys.path.insert(0, str(ROOT / "scripts"))
import build_digest as bd  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

MARKET, WEEK = "israel-renewables", "2026-11-22"
base = (ROOT / "markets" / MARKET / "digests" / "test" / "2026-12-01_digest.html").read_text(encoding="utf-8")
checks = []


def check(name, good):
    checks.append((name, bool(good)))


def count(t, name):
    s = bd.section(t, name)
    return len(re.findall(r"<li\b", s[2].group(1))) if s and s[2] else None


def flag(t, which, text=" (unverified, paywalled)"):
    ul = bd.section(t, "New releases")[2]
    items = re.findall(r"<li\b.*?</li>", ul.group(1), re.S)
    body = ul.group(1)
    for k in which:
        body = body.replace(items[k], items[k].replace("</li>", text + "</li>"))
    return t[:ul.start(1)] + body + t[ul.end(1):]


tmp = Path(tempfile.mkdtemp(prefix="relmove_"))


def verify(t):
    p = tmp / "x_digest.html"
    p.write_text(t, encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "history.py"), "verify",
                        "--market", MARKET, "--week", WEEK, "--digest", str(p)],
                       capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    return r.returncode


nr0, aw0 = count(base, "New releases"), count(base, "Also worth knowing")
t1 = flag(base, [0])
o1, n1 = bd.move_unverified_releases(t1)
check("1. verify fails on a paywalled New releases item (as before)", verify(t1) == 1)
check("2. the item is moved: one fewer in New releases, one more in Also worth knowing, flag kept",
      count(o1, "New releases") == nr0 - 1 and count(o1, "Also worth knowing") == aw0 + 1
      and "(unverified, paywalled)" in bd.section(o1, "Also worth knowing")[2].group(1) and n1)
check("3. a run-note line names it, before the History line",
      "Moved from New releases to Also worth knowing" in o1
      and o1.index("Moved from New releases") < o1.index("History:") and n1[0] in o1)
check("4. verify passes after the move", verify(o1) == 0)

# the moved item is the last one in Also worth knowing
moved = re.findall(r"<li\b.*?</li>", bd.section(o1, "Also worth knowing")[2].group(1), re.S)[-1]
orig = re.findall(r"<li\b.*?</li>", bd.section(base, "New releases")[2].group(1), re.S)[0]
link = re.search(r"<a\b.*?</a>", orig, re.S).group(0)
check("5. moved item is one line: Takeaway dropped, first line, source link and flag kept",
      "Takeaway" not in moved and "<br" not in moved and link in moved and "(unverified, paywalled)" in moved
      and orig.split("<br>")[0].split(">", 1)[1] in moved)
inner = base.replace(orig, orig.replace("Example Paywall</a>)", "Example Paywall</a> (unverified, paywalled))"), 1)
o5, _ = bd.move_unverified_releases(inner)
m5 = re.findall(r"<li\b.*?</li>", bd.section(o5, "Also worth knowing")[2].group(1), re.S)[-1]
check("6. flag inside the source brackets is kept too, Takeaway dropped",
      "Takeaway" not in m5 and "Example Paywall</a> (unverified, paywalled))" in m5)
mid = bd.one_line('<li>Fact line<br><i>Takeaway:</i> paywalled detail only, more text (<a href="x">S</a>)</li>')
check("7. a flag only in the dropped Takeaway text is added back",
      "Takeaway" not in mid and "(paywalled)" in mid and '<a href="x">S</a>' in mid)
o2, n2 = bd.move_unverified_releases(flag(base, [0, 1, 2], " (unverified, headline only)"))
check("8. all flagged: New releases heading removed, all moved, verify passes",
      len(n2) == nr0 and bd.section(o2, "New releases") is None
      and count(o2, "Also worth knowing") == aw0 + nr0 and verify(o2) == 0)
t3 = re.sub(r'<tr><td[^>]*>\s*<div[^>]*>Also worth knowing</div>\s*<ul.*?</ul>\s*</td></tr>', "", t1, flags=re.S)
o3, n3 = bd.move_unverified_releases(t3)
check("9. no Also worth knowing section: one is added before the Run note, verify passes",
      bd.section(t3, "Also worth knowing") is None and count(o3, "Also worth knowing") == 1
      and o3.index(">Also worth knowing<") < o3.index(">Run note<") and verify(o3) == 0)
o4, n4 = bd.move_unverified_releases(base)
check("10. nothing flagged: the digest is unchanged", o4 == base and n4 == [])
for f in tmp.iterdir():
    os.remove(f)
tmp.rmdir()

print("=== Release-move test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
