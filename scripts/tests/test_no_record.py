"""Test run_digest.py --no-record (test runs that leave no trace).

Works in a temporary copy of the project (scripts, settings and made-up israeli-credit
data with a 2026-11-29 digest, from fixture_project.py), so the real run_state.json and news_history.csv
are never touched. Claude is replaced by a stand-in that does what /digest does at the
end: writes the digest and run note, and runs the real `history.py record`. The trust
check, collector and internet check are skipped. No email is sent (dry runs only).

Checks:
  1. --dry-run --no-record: run_state.json and news_history.csv byte-identical
     (SHA-256 before and after); the .eml is written; the run note says no-record;
     history.py record logged "record skipped (no-record)"
  2. history.py record called directly with MARKET_AGENT_NO_RECORD=1 writes nothing
  3. --no-record without --dry-run fails (exit 2, error message), nothing written
  4. --no-record alerts are off: a failed run logs the alert only (no alert .eml,
     no ALERT_NOT_SENT file for the catch-up)
  5. a plain --dry-run with MARKET_AGENT_NO_RECORD=1 left in the parent environment
     still records history rows and writes run_state.json (the variable is removed
     from Claude's environment)
  6. history.py check never creates a missing history file in a no-record run
  7. build_digest.py in a no-record run (MARKET_AGENT_NO_RECORD=1, or --test) reads
     and writes in digests/test/ only; without either it never reads digests/test/
  8. the whole project tree before and after check 1's run (SHA-256 of every file):
     the only changes are in markets/<id>/digests/test/, logs/, and the news files, where
     news files may gain rows but existing rows stay unchanged: if the collector only
     appended, the old file's bytes are an exact prefix of the new file; if it rewrote
     the file (it does: it re-sorts by date), every old row is still there, unchanged.
     The stand-in for the collector rewrites the covered week's file with one new row,
     as the real collector does when it finds a late story. Python's __pycache__
     folders are not state and are left out. news_history.csv is
     markets/<id>/news_history.csv and must stay byte-identical. The stand-in for
     Claude runs the real history.py check, so the repeat check's working file is
     covered: digests/test/<week>_checked.csv in a test run, news/ untouched.
     8f tests the news-file rule itself: an append and a rewrite pass; a changed or
     removed old row fails
  9. a test digest never counts as an earlier digest: history.py covered lists a real
     digest dated in the window but not the same digest in digests/test/
 10. a draft config (setup_status: draft): a run without --dry-run stops (exit 2, error,
     nothing written); --dry-run --no-record still runs and touches only the allowed paths
The no-record digest of check 1 is in digests/test/ and nothing of it in digests/.

Usage:  py scripts/tests/test_no_record.py
Exit code 0 if every check passes, 1 otherwise.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

from fixture_project import make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
MARKET = "israeli-credit"
WEEK = "2026-11-22"
SRC_DIGEST = "2026-11-29"
TODAY = date.today().isoformat()
NOTE = "Test run: no-record (history and run state untouched)"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

checks = []


def check(name, good):
    checks.append((name, bool(good)))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else "missing"


def snapshot(root):
    """{relative path: SHA-256} of every file under root, without __pycache__."""
    return {q.relative_to(root).as_posix(): sha(q) for q in root.rglob("*")
            if q.is_file() and "__pycache__" not in q.parts}


def changed(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def news_files(root):
    """{relative path: bytes} of every markets/*/news/*_news.csv (to compare rows later)."""
    return {q.relative_to(root).as_posix(): q.read_bytes() for q in root.glob("markets/*/news/*_news.csv")}


def news_change_ok(old, new):
    """(ok, how) for a news file: it may gain rows, its existing rows stay unchanged.
    Appended: the old bytes are an exact prefix of the new file. Rewritten (the collector
    re-sorts by date): every old row is still there, field for field, as often as before."""
    import csv
    import io
    from collections import Counter
    if new is None:
        return False, "removed"
    if old is None:
        return True, "new file"
    if new.startswith(old):
        return True, "appended (old bytes are an exact prefix)"

    def rows(b):
        r = list(csv.reader(io.StringIO(b.decode("utf-8-sig"))))
        return (r[0] if r else []), Counter(tuple(x) for x in r[1:])
    (h_old, r_old), (h_new, r_new) = rows(old), rows(new)
    if h_old != h_new:
        return False, f"header changed: {h_old} -> {h_new}"
    missing = r_old - r_new
    if missing:
        return False, f"{sum(missing.values())} existing row(s) changed or removed"
    return True, f"rewritten, existing rows unchanged, {sum(r_new.values()) - sum(r_old.values())} row(s) added"


def not_allowed(paths, news_before, news_after):
    """Changed paths outside digests/test/ and logs/, and news files whose old rows changed."""
    ok = (f"markets/{MARKET}/digests/test/", "logs/")
    bad = []
    for x in paths:
        if x.startswith(ok):
            continue
        if x in news_before or x in news_after:
            good, how = news_change_ok(news_before.get(x), news_after.get(x))
            if good:
                continue
            x = f"{x} ({how})"
        bad.append(x)
    return bad


# ---------------------------------------------------------------- temporary project
tmp = Path(tempfile.mkdtemp(prefix="norecord_"))
shutil.copytree(ROOT / "scripts", tmp / "scripts", ignore=shutil.ignore_patterns("__pycache__", "tests"))
for name in ("settings.yaml", "CLAUDE.md"):
    if (ROOT / name).exists():
        shutil.copy2(ROOT / name, tmp / name)
shutil.copytree(ROOT / "specs", tmp / "specs")
src_m, m = ROOT / "markets" / MARKET, tmp / "markets" / MARKET
(m / "digests").mkdir(parents=True)
(m / "deck").mkdir()
(tmp / "logs").mkdir()
shutil.copy2(src_m / "config.yaml", m / "config.yaml")
shutil.copytree(src_m / "news", m / "news")
shutil.copy2(src_m / "news_history.csv", m / "news_history.csv")
if (src_m / "deck" / "deck-key-facts.md").exists():
    shutil.copy2(src_m / "deck" / "deck-key-facts.md", m / "deck" / "deck-key-facts.md")
for suffix in ("_digest.html", "_included.txt"):
    shutil.copy2(src_m / "digests" / f"{SRC_DIGEST}{suffix}", m / "digests" / f"{SRC_DIGEST}{suffix}")
# a run state with another week in it (the test week is not sent yet)
(m / "digests" / "run_state.json").write_text(
    json.dumps({"2026-11-15": {"digest_date": "2026-11-24", "sent_at": "2026-11-24T10:00:00"}}, indent=2),
    encoding="utf-8")
hist, state = m / "news_history.csv", m / "digests" / "run_state.json"

# the stand-in for Claude: writes the digest like /digest and runs the real record step
(tmp / "fake_claude.py").write_text(r'''
import json, os, re, shutil, subprocess, sys
from datetime import date
from pathlib import Path
root = Path(__file__).resolve().parent
prompt = sys.argv[sys.argv.index("-p") + 1]
market, week = prompt.split()[1], prompt.split()[2].split("=")[1]
(root / "logs" / "fake_claude_env.txt").write_text(os.environ.get("MARKET_AGENT_NO_RECORD", "<not set>"))
if os.environ.get("FAKE_MODE") == "fail":
    print(json.dumps({"type": "result", "is_error": False,
                      "result": "DIGEST_FAILED: step 3, simulated failure"}))
    sys.exit(0)
d, today = root / "markets" / market / "digests", date.today().isoformat()
out = d / "test" if "no-record" in prompt.split() else d   # as build_digest.py does
out.mkdir(exist_ok=True)
rc = subprocess.run([sys.executable, "scripts/history.py", "check", "--market", market, "--week", week],
                    cwd=root, capture_output=True, text=True, encoding="utf-8")   # step 1.2 of /digest
(root / "logs" / "fake_claude_check.txt").write_text(rc.stdout + rc.stderr, encoding="utf-8")
page = (d / "SRC_digest.html").read_text(encoding="utf-8")
# items written before the later "no change" rule are left out, as run_digest's simulations do
page = re.sub(r"<li[^>]*>(?:(?!</li>).)*\bno change\b(?:(?!</li>).)*</li>\s*", "", page, flags=re.S | re.I)
if "no-record" in prompt.split():
    page = re.sub(r"History:[^<]*", "NOTE", page)
(out / f"{today}_digest.html").write_text(page, encoding="utf-8")
shutil.copy2(d / "SRC_included.txt", out / f"{today}_included.txt")
r = subprocess.run([sys.executable, "scripts/history.py", "record", "--market", market, "--week", week,
                    "--digest-date", today, "--included", str(out / f"{today}_included.txt")],
                   cwd=root, capture_output=True, text=True, encoding="utf-8")
(root / "logs" / "fake_claude_record.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
print(json.dumps({"type": "result", "is_error": False,
                  "result": f"record exit {r.returncode}\nDIGEST_OK {out.relative_to(root).as_posix()}/{today}_digest.html"}))
'''.replace("SRC", SRC_DIGEST).replace("NOTE", NOTE), encoding="utf-8")

# the driver: run_digest.main() with the trust check, collector and internet check skipped
(tmp / "driver.py").write_text(r'''
import sys
from pathlib import Path
root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / "scripts"))
import run_digest as rd
rd.Run.trust_check = lambda self: None


def fake_collect(self):
    """As the real collector does with a late story: one new row in the covered week's
    file, the file rewritten in date order (collect_news.write_csv)."""
    import collect_news as cn
    p = root / "markets" / self.market / "news" / f"{self.args.week}_news.csv"
    rows = cn.read_week_file(p)
    rows.append({"date": self.args.week, "source": "Test source", "title": "A late story the collector found",
                 "link": "https://example.test/late-story", "language": "en", "keyword_matched": "test"})
    cn.write_csv(p, sorted(rows, key=lambda r: r["date"], reverse=True))


rd.Run.collect = fake_collect
rd.Run.wait_online = lambda self, *a, **k: None
rd.find_claude = lambda: "FAKE_CLAUDE"
real = rd.run_cmd
def run_cmd(cmd, **kw):
    if cmd and cmd[0] == "FAKE_CLAUDE":
        cmd = [sys.executable, str(root / "fake_claude.py"), *cmd[1:]]
    return real(cmd, **kw)
rd.run_cmd = run_cmd
sys.argv = ["run_digest.py", *sys.argv[1:]]
sys.exit(rd.main())
''', encoding="utf-8")


def run_driver(*args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k != "MARKET_AGENT_NO_RECORD"}
    env.update(env_extra or {})
    r = subprocess.run([sys.executable, "-X", "utf8", str(tmp / "driver.py"), "--market", MARKET,
                        "--week", WEEK, *args], cwd=tmp, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, timeout=300)
    return r.returncode, r.stdout + r.stderr


def latest_log():
    logs = sorted((tmp / "logs").glob(f"run_digest_{MARKET}_*.log"), key=lambda p: p.stat().st_mtime)
    return logs[-1].read_text(encoding="utf-8", errors="replace") if logs else ""


def emls(pattern):
    return sorted(p.name for p in (tmp / "logs").glob(pattern))


def rows_for(day):
    import csv
    with open(hist, encoding="utf-8-sig", newline="") as f:
        return sum(1 for r in csv.DictReader(f) if r.get("digest_date") == day)


try:
    # 1. --dry-run --no-record
    snap0, news0 = snapshot(tmp), news_files(tmp)
    before = (sha(hist), sha(state))
    print(f"Before: news_history.csv {before[0][:16]}  run_state.json {before[1][:16]}")
    code, out = run_driver("--dry-run", "--no-record")
    after = (sha(hist), sha(state))
    snap1, news1 = snapshot(tmp), news_files(tmp)
    print(f"After:  news_history.csv {after[0][:16]}  run_state.json {after[1][:16]}  (exit {code})")
    log1 = latest_log()
    if code:
        print("RUN 1 OUTPUT:", out[-1500:], "LOG:", log1[-2500:], sep="\n")
    rec = (tmp / "logs" / "fake_claude_record.txt").read_text(encoding="utf-8") \
        if (tmp / "logs" / "fake_claude_record.txt").exists() else ""
    check("1a. --dry-run --no-record finishes (exit 0)", code == 0)
    check("1b. news_history.csv byte-identical (SHA-256)", before[0] == after[0])
    check("1c. run_state.json byte-identical (SHA-256)", before[1] == after[1])
    check("1d. Claude got MARKET_AGENT_NO_RECORD=1 and 'no-record' in the prompt",
          (tmp / "logs" / "fake_claude_env.txt").read_text() == "1" and "collected no-record" in log1)
    check("1e. history.py record logged 'record skipped (no-record)'", "record skipped (no-record)" in rec)
    check("1f. the .eml is still written", any(TODAY in n for n in emls(f"email_{MARKET}_*.eml")))
    test_digest = m / "digests" / "test" / f"{TODAY}_digest.html"
    check("1g. run note says the no-record line", test_digest.exists() and NOTE in test_digest.read_text(encoding="utf-8"))
    check("1j. the test digest is in digests/test/, nothing of it in digests/",
          (m / "digests" / "test" / f"{TODAY}_included.txt").exists()
          and not list((m / "digests").glob(f"{TODAY}_*")))
    check("1h. log start line says NO-RECORD and alerts off",
          "NO-RECORD (history and run state untouched; alerts off, log only)" in log1)
    check("1i. no history backup made", not (m / "history_backups").exists())
    diff1 = changed(snap0, snap1)
    bad = not_allowed(diff1, news0, news1)
    if bad:
        print("  changed outside the allowed paths:", bad)
    wk_news = f"markets/{MARKET}/news/{WEEK}_news.csv"
    how8e = news_change_ok(news0.get(wk_news), news1.get(wk_news))
    gained = len(news1.get(wk_news, b"").splitlines()) - len(news0.get(wk_news, b"").splitlines())
    print(f"  (8e: {wk_news}: {how8e[1]}, {gained} row(s) added)")
    check("8e. the covered week's news file gained the collector's row; its existing rows are unchanged",
          wk_news in diff1 and how8e[0] and gained == 1)
    hdr = b"\xef\xbb\xbfdate,source,title,link,language,keyword_matched\r\n"
    r1, r2 = b"2026-11-23,A,First,https://a.test/1,en,k\r\n", b"2026-11-24,B,Second,https://b.test/2,he,k\r\n"
    r3 = b"2026-11-25,C,Third,https://c.test/3,en,k\r\n"
    cases = [news_change_ok(hdr + r2 + r1, hdr + r2 + r1 + r3)[0],           # appended: prefix
             news_change_ok(hdr + r2 + r1, hdr + r3 + r2 + r1)[0],           # rewritten, rows kept
             not news_change_ok(hdr + r2 + r1, hdr + r3 + r2 + r1.replace(b"First", b"Frist"))[0],  # row changed
             not news_change_ok(hdr + r2 + r1, hdr + r3 + r2)[0],            # row removed
             not news_change_ok(hdr + r2 + r1, None)[0]]                      # file removed
    check("8f. news-file rule: append and rewrite pass; a changed, removed row or file fails", all(cases))
    check("8a. whole tree: changes only in digests/test/, logs/, and news files that only gained rows",
          code == 0 and not bad and any(x.startswith(f"markets/{MARKET}/digests/test/") for x in diff1))
    check("8b. news_history.csv is markets/<id>/news_history.csv, present and unchanged",
          hist == tmp / "markets" / MARKET / "news_history.csv" and hist.exists()
          and f"markets/{MARKET}/news_history.csv" not in diff1)
    check("8d. the repeat check's working file is digests/test/<week>_checked.csv; news/<week>_checked.csv unchanged",
          f"markets/{MARKET}/digests/test/{WEEK}_checked.csv" in diff1
          and f"markets/{MARKET}/news/{WEEK}_checked.csv" not in diff1)
    check("8c. nothing in digests/ outside digests/test/ changed (run_state.json, real digests)",
          not [x for x in diff1 if x.startswith(f"markets/{MARKET}/digests/")
               and not x.startswith(f"markets/{MARKET}/digests/test/")])

    # 9. a test digest never counts as an earlier digest
    def covered(week):
        r = subprocess.run([sys.executable, "-X", "utf8", "scripts/history.py", "covered", "--market", MARKET,
                            "--week", week], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
        return r.stdout + r.stderr
    tdir1 = m / "digests" / "test"
    shutil.copy2(m / "digests" / f"{SRC_DIGEST}_digest.html", tdir1 / "2026-12-01_digest.html")
    out9a = covered("2026-11-29")
    shutil.copy2(m / "digests" / f"{SRC_DIGEST}_digest.html", m / "digests" / "2026-12-01_digest.html")
    out9b = covered("2026-11-29")
    (m / "digests" / "2026-12-01_digest.html").unlink()
    (tdir1 / "2026-12-01_digest.html").unlink()
    check("9. history.py covered: a digest in digests/test/ never counts; the same file in digests/ does",
          "2026-12-01" not in out9a and "2026-12-01" in out9b)

    # 2. history.py record directly with the variable set
    before = sha(hist)
    r = subprocess.run([sys.executable, "-X", "utf8", "scripts/history.py", "record", "--market", MARKET,
                        "--week", WEEK, "--digest-date", "2099-01-01", "--included",
                        str(m / "digests" / f"{SRC_DIGEST}_included.txt")], cwd=tmp, capture_output=True,
                       text=True, encoding="utf-8", env=dict(os.environ, MARKET_AGENT_NO_RECORD="1"))
    check("2. history.py record with MARKET_AGENT_NO_RECORD=1: exit 0, refuses, file unchanged",
          r.returncode == 0 and "record skipped (no-record)" in r.stdout + r.stderr and sha(hist) == before)

    # 3. --no-record without --dry-run
    before = (sha(hist), sha(state))
    n_logs = len(list((tmp / "logs").glob("*.log")))
    code, out = run_driver("--no-record")
    check("3. --no-record without --dry-run fails (exit 2, error), nothing written",
          code == 2 and "--no-record is only allowed together with --dry-run" in out
          and (sha(hist), sha(state)) == before and len(list((tmp / "logs").glob("*.log"))) == n_logs)

    # 4. alerts off with --no-record
    before = (sha(hist), sha(state))
    alerts_before = emls("*alert*.eml")
    code, out = run_driver("--dry-run", "--no-record", env_extra={"FAKE_MODE": "fail"})
    log4 = latest_log()
    check("4. --no-record failure: alert logged only (no alert .eml, no ALERT_NOT_SENT), nothing written",
          code == 1 and "Alert 'failed' not sent (no-record test run, alerts off)" in log4
          and emls("*alert*.eml") == alerts_before and not list((tmp / "logs").glob("ALERT_NOT_SENT_*"))
          and (sha(hist), sha(state)) == before)

    # 5. plain --dry-run with a leftover variable in the parent environment
    for p in (m / "digests").glob(f"{TODAY}_*"):
        p.unlink()
    rows_before = rows_for(TODAY)
    code, out = run_driver("--dry-run", env_extra={"MARKET_AGENT_NO_RECORD": "1"})
    st = json.loads(state.read_text(encoding="utf-8")).get(WEEK, {})
    check("5a. plain --dry-run with the variable left in the parent environment: exit 0", code == 0)
    check("5b. Claude did not get the variable", (tmp / "logs" / "fake_claude_env.txt").read_text() == "<not set>")
    check("5c. history rows still recorded", rows_before == 0 and rows_for(TODAY) > 0)
    check("5d. run_state.json written as before (mode dry-run, dry_run_at, no sent_at)",
          st.get("mode") == "dry-run" and "dry_run_at" in st and "sent_at" not in st)
    check("5e. a normal run still writes the repeat check's file in news/",
          (m / "news" / f"{WEEK}_checked.csv").exists())
    print(f"  (test 5 recorded {rows_for(TODAY)} rows for {TODAY} in the temporary copy)")

    # 6. history.py check never creates a missing history file in a no-record run
    hist.unlink()

    def check_run(extra):
        env = {k: v for k, v in os.environ.items() if k != "MARKET_AGENT_NO_RECORD"}
        env.update(extra)
        return subprocess.run([sys.executable, "-X", "utf8", "scripts/history.py", "check", "--market", MARKET,
                               "--week", WEEK], cwd=tmp, capture_output=True, text=True,
                              encoding="utf-8", env=env)

    r = check_run({"MARKET_AGENT_NO_RECORD": "1"})
    check("6a. check with MARKET_AGENT_NO_RECORD=1 and no history file: exit 0, file not created",
          r.returncode == 0 and not hist.exists() and "is not created" in r.stdout + r.stderr)
    r = check_run({})
    check("6b. the same check without the variable still creates the header-only file",
          r.returncode == 0 and hist.exists() and "Created" in r.stdout + r.stderr)

    # 7. build_digest.py: a no-record run reads and writes in digests/test/ only
    tdir = m / "digests" / "test"
    tdir.mkdir(exist_ok=True)
    (tdir / f"{SRC_DIGEST}_draft.html").write_text(
        "<html><head><title>[[DATE_RANGE]]</title></head><body><p>[[DATE_RANGE]]</p></body></html>",
        encoding="utf-8")
    real = m / "digests" / f"{SRC_DIGEST}_digest.html"
    real_before = sha(real)

    def build(extra_args, extra_env):
        env = {k: v for k, v in os.environ.items() if k != "MARKET_AGENT_NO_RECORD"}
        env.update(extra_env)
        return subprocess.run([sys.executable, "-X", "utf8", "scripts/build_digest.py", "--market", MARKET,
                               "--date", SRC_DIGEST, "--week", WEEK, *extra_args], cwd=tmp,
                              capture_output=True, text=True, encoding="utf-8", env=env)

    r = build([], {"MARKET_AGENT_NO_RECORD": "1"})
    check("7a. build_digest with MARKET_AGENT_NO_RECORD=1 writes digests/test/ only, real digest unchanged",
          r.returncode == 0 and (tdir / f"{SRC_DIGEST}_digest.html").exists()
          and (tdir / f"{SRC_DIGEST}_included.txt").exists() and sha(real) == real_before)
    (tdir / f"{SRC_DIGEST}_digest.html").unlink()
    r = build(["--test"], {})
    check("7b. build_digest --test does the same",
          r.returncode == 0 and (tdir / f"{SRC_DIGEST}_digest.html").exists() and sha(real) == real_before)
    r = build([], {})
    check("7c. without either it never reads digests/test/ (no draft in digests/: error, nothing written)",
          r.returncode == 1 and "_draft.html" in r.stdout and sha(real) == real_before)

    # 10. a draft config: live runs refused, test runs allowed
    cfg_text = (m / "config.yaml").read_text(encoding="utf-8")
    (m / "config.yaml").write_text(cfg_text + "\nsetup_status: draft\n", encoding="utf-8")
    snap_a = snapshot(tmp)
    code, out = run_driver()
    snap_b, news_b = snapshot(tmp), news_files(tmp)
    check("10a. draft config, no --dry-run: exit 2, 'is a draft' error, nothing written (not even a log)",
          code == 2 and "is a draft (setup_status: draft)" in out and changed(snap_a, snap_b) == [])
    for p_ in list(tdir.glob(f"{TODAY}_*")):
        p_.unlink()
    code, out = run_driver("--dry-run", "--no-record")
    snap_c, news_c = snapshot(tmp), news_files(tmp)
    bad = not_allowed(changed(snap_b, snap_c), news_b, news_c)
    check("10b. draft config, --dry-run --no-record: runs (exit 0), only allowed paths change",
          code == 0 and not bad and (tdir / f"{TODAY}_digest.html").exists())
    (m / "config.yaml").write_text(cfg_text, encoding="utf-8")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("=== No-record test ===")
for name, good in checks:
    print(f"  {'PASS' if good else 'FAIL'}  {name}")
failed = sum(1 for _, g in checks if not g)
print(f"  {len(checks) - failed}/{len(checks)} passed")
sys.exit(1 if failed else 0)
