"""
findings.py - the checker's findings files and the allow-list report, shared by
new_market.py and deck/build_deck.py.

Findings files are the checker agent's output (.claude/agents/checker.md), saved verbatim
by the builder, one file a round:
    markets/<id>/setup/checks/config.r<N>.md, digest.r<N>.md       (/new-market)
    markets/<id>/deck/work/checks/<chapter>.r<N>.md, deck.r<N>.md   (/build-deck)
Each starts with "# Checker findings: <mode> <market> [<chapter>] round <N>" and has one
"Summary: <n> must fix, <n> should fix, <n> for Michael to decide" line. A round is
recorded with the file's SHA-256, so a file changed afterwards is detected.

The allow-list report: the domains of pages opened during a run (fact URLs, the
builder's log, the checker's findings) that .claude/settings.json does not allow,
so they asked Michael for permission; and anything in .claude/settings.local.json,
where "Yes, and don't ask again" answers are saved.
"""
import hashlib
import json
import re
import urllib.parse as up
from datetime import datetime
from pathlib import Path

SUMMARY_RE = re.compile(r"^Summary:\s*(\d+)\s+must fix,\s*(\d+)\s+should fix,\s*(\d+)\s+for Michael to decide\s*$",
                        re.M | re.I)
HEADER_RE = re.compile(r"^# Checker findings:\s*(\S+)\s+(\S+)(?:\s+(\S+))?\s+round\s+(\d+)\s*$", re.I)
URL_RE = re.compile(r"https?://[^\s)\]>\"'|`]+")
RULE_RE = re.compile(r"^WebFetch\(domain:([^)]+)\)$")


class FindingsError(Exception):
    pass


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_round(path, root, mode, market, round_no, name=None):
    """Check a findings file and return its record for the state file."""
    p = Path(path)
    if not p.exists():
        raise FindingsError(f"no findings file {p}")
    text = p.read_text(encoding="utf-8")
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    m = HEADER_RE.match(first)
    want = f"# Checker findings: {mode} {market}{' ' + name if name else ''} round {round_no}"
    if not m or (m.group(1), m.group(2), m.group(3) or None, int(m.group(4))) != (mode, market, name, round_no):
        raise FindingsError(f"{p.name}: the first line must be '{want}' (the checker's own header); "
                            f"found '{first[:120]}'. Save the checker's output verbatim")
    sums = SUMMARY_RE.findall(text)
    if len(sums) != 1:
        raise FindingsError(f"{p.name}: needs exactly one 'Summary: <n> must fix, <n> should fix, <n> for Michael "
                            f"to decide' line (found {len(sums)}). Save the checker's output verbatim")
    line = SUMMARY_RE.search(text).group(0).strip()
    must, should, michael = (int(x) for x in sums[0])
    return {"round": round_no, "file": p.resolve().relative_to(Path(root).resolve()).as_posix(),
            "sha256": sha256(p), "summary": line, "must_fix": must, "should_fix": should, "michael": michael,
            "recorded": datetime.now().isoformat(timespec="seconds")}


def verify(checks, root):
    """Problems with recorded findings files: missing, or changed after they were recorded."""
    out = []
    for c in checks:
        p = Path(root) / c["file"]
        if not p.exists():
            out.append(f"{c['file']}: missing (recorded {c['recorded']})")
        elif sha256(p) != c["sha256"]:
            out.append(f"{c['file']}: changed after check-round recorded it (SHA-256 differs); "
                       f"the checker's findings must stay as it wrote them")
    return out


# ---------------------------------------------------------------- allow list
def hosts_in(texts):
    out = set()
    for t in texts:
        for u in URL_RE.findall(t or ""):
            h = up.urlsplit(u.rstrip(".,;:")).hostname
            if h:
                out.add(h.lower())
    return out


def _rules(path):
    try:
        st = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return list((st.get("permissions") or {}).get("allow") or [])


def prompted(hosts, root):
    """{"proposed": allow lines for hosts settings.json does not allow (they prompted),
        "local": allow lines in settings.local.json (saved by "don't ask again" answers)}."""
    root = Path(root)
    allowed = {m.group(1).lower() for r in _rules(root / ".claude" / "settings.json")
               if (m := RULE_RE.match(r))}
    proposed = sorted(f"WebFetch(domain:{h})" for h in hosts if h not in allowed)
    local = _rules(root / ".claude" / "settings.local.json")
    return {"proposed": proposed, "local": local}
