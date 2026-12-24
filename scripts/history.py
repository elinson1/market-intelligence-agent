"""
history.py - repeat check, digest link check and history log for the weekly digest.

No Claude API, no paid services. Three steps, each its own subcommand:

  py scripts/history.py check  --market israeli-credit
      Marks every row of this week's news file "new" or "repeat" against
      news_history.csv. Only rows with in_digest = yes from digests of earlier
      weeks (within repeat_check_weeks) count; stories never used in a digest
      do not block a story later.
      Repeat = same link, or a title at least repeat_title_similarity alike.
      Writes markets/<id>/news/<week>_checked.csv (in a --no-record test run:
      markets/<id>/digests/test/<week>_checked.csv). Creates news_history.csv
      (header only) if it does not exist yet (never in a test run).

  py scripts/history.py verify --market israeli-credit --digest <digest.html>
      Checks the finished digest: every link must be in this week's news file
      (anything else is logged as made up), every bullet has a link and its
      source name, no em dashes, no full stop at the end of bullets, no
      "billion/million/trillion" (use B, M, T). Exit 1 if anything fails.

  py scripts/history.py record --market israeli-credit --digest-date 2026-11-24 --included <links.txt>
      Appends this week's items to news_history.csv with in_digest yes/no.
      links.txt holds the digest's links, one per line. Links already in the
      history are not added again, unless they went into this digest (an
      "Update"). Old rows are never changed or deleted. A backup is saved to
      markets/<id>/history_backups/ first, and a digest date already in the
      history is refused (no double recording).

  py scripts/history.py covered --market israeli-credit
      Lists the stories in the last 4 digests, for the repeat check. Test digests
      (run_digest.py --dry-run --no-record, kept in digests/test/) never count.

Optional for all: --week YYYY-MM-DD (week start date) to use another week's file.
Packages: py -m pip install feedparser requests pyyaml
"""

import argparse
import csv
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_news import (ROOT, load_config, normalize_link, normalize_title,  # noqa: E402
                          week_start_date)

HISTORY_COLUMNS = ["date", "source", "title", "link", "first_seen", "in_digest", "digest_date"]
CHECKED_EXTRA = ["status", "matched_title", "matched_date", "matched_link"]
UNIT_WORDS = re.compile(r"\b(billion|million|trillion|bn|mn)\b", re.I)

log = logging.getLogger("history")


# ---------------------------------------------------------------- shared

def setup_logging(market_id: str, step: str) -> Path:
    (ROOT / "logs").mkdir(exist_ok=True)
    path = ROOT / "logs" / f"history_{step}_{market_id}_{datetime.now():%Y%m%d_%H%M%S}.log"
    log.setLevel(logging.INFO)
    fh = logging.FileHandler(path, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(fh)
    return path


def say(msg: str, level=logging.INFO):
    log.log(level, msg)
    print(msg)


def market_paths(market: str, cfg: dict, week: str = None):
    mdir = ROOT / "markets" / market
    if week:
        wk = date.fromisoformat(week)
    else:
        wk = week_start_date(date.today(), cfg.get("week_start", "monday"))
    news = mdir / "news" / f"{wk:%Y-%m-%d}_news.csv"
    checked = mdir / "news" / f"{wk:%Y-%m-%d}_checked.csv"
    if no_record():  # a test run's working file stays with the test digest
        checked = mdir / "digests" / TEST_DIGEST_DIR / f"{wk:%Y-%m-%d}_checked.csv"
    return mdir / "news_history.csv", news, checked


def read_csv(path: Path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


TEST_DIGEST_DIR = "test"            # digests/test/: --no-record test digests
TEST_RUN_NOTE = "Test run: no-record"


def is_test_digest(path: Path) -> bool:
    """A --no-record test digest: in digests/test/, or left in digests/ by an older test
    run (its run note has the no-record History line). Nobody received it, so it never
    counts as an earlier digest."""
    if path.parent.name == TEST_DIGEST_DIR:
        return True
    try:
        return TEST_RUN_NOTE in path.read_text(encoding="utf-8")
    except OSError:
        return False


def no_record() -> bool:
    """True in a run_digest.py --dry-run --no-record test run: nothing is written to
    news_history.csv (record refuses, check does not create the file)."""
    return os.environ.get("MARKET_AGENT_NO_RECORD") == "1"


def ensure_history(path: Path):
    if not path.exists():
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerow(HISTORY_COLUMNS)
        say(f"Created {path.relative_to(ROOT)} (header only)")


def is_hebrew(text: str) -> bool:
    return bool(re.search(r"[֐-׿]", text))


# ---------------------------------------------------------------- check

def cmd_check(args, cfg):
    history_path, news_path, checked_path = market_paths(args.market, cfg, args.week)
    if not news_path.exists():
        say(f"No news file {news_path.relative_to(ROOT)}. Run collect_news.py first", logging.ERROR)
        return 1
    if no_record() and not history_path.exists():  # a no-record test run never creates the file
        say("no-record: news_history.csv does not exist and is not created; no earlier digests")
    else:
        ensure_history(history_path)

    weeks = int(cfg.get("repeat_check_weeks", 5))
    threshold = float(cfg.get("repeat_title_similarity", 0.85))
    cutoff = (date.today() - timedelta(weeks=weeks)).isoformat()
    week_start = date.fromisoformat(news_path.name[:10])
    # This week's own digest is sent the day after the week ends (Sunday) or later, so
    # earlier digests are dated on or before this week's Saturday.
    upper = (week_start + timedelta(days=7)).isoformat()
    today = date.today().isoformat()
    # Only stories that went into an earlier week's digest can make a row a repeat.
    # Rows never used in a digest, and this week's own digest (on a rebuild, dated
    # after the week or today), never block a story.
    history = [h for h in (read_csv(history_path) if history_path.exists() else [])
               if h.get("in_digest") == "yes"
               and cutoff <= (h.get("digest_date") or "") < upper
               and h.get("digest_date") != today]
    say(f"Repeat check: {len(history)} history rows used in digests from {cutoff} to before "
        f"{upper} ({weeks} weeks), title similarity >= {threshold}")

    by_link = {normalize_link(h["link"]): h for h in history}
    hist_titles = [(normalize_title(h["title"]), is_hebrew(h["title"]), h) for h in history]

    rows = read_csv(news_path)
    out, n_repeat = [], 0
    for r in rows:
        match = by_link.get(normalize_link(r["link"]))
        if match is None:
            t, heb = normalize_title(r["title"]), is_hebrew(r["title"])
            best, best_score = None, 0.0
            for ht, hheb, h in hist_titles:
                if hheb != heb:
                    continue
                score = SequenceMatcher(None, t, ht).ratio()
                if score > best_score:
                    best, best_score = h, score
            if best is not None and best_score >= threshold:
                match = best
        row = dict(r)
        if match:
            n_repeat += 1
            row.update(status="repeat", matched_title=match["title"],
                       matched_date=match.get("first_seen", ""), matched_link=match["link"])
            log.info("REPEAT %s | %s  ~ %s", r["source"], r["title"], match["title"])
        else:
            row.update(status="new", matched_title="", matched_date="", matched_link="")
        out.append(row)

    checked_path.parent.mkdir(parents=True, exist_ok=True)
    with open(checked_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) + CHECKED_EXTRA if rows else
                           ["date", "source", "title", "link", "language", "keyword_matched"] + CHECKED_EXTRA)
        w.writeheader()
        w.writerows(out)
    say(f"{len(out)} rows: {len(out) - n_repeat} new, {n_repeat} repeat. "
        f"Saved {checked_path.relative_to(ROOT)}")
    return 0


# ---------------------------------------------------------------- verify

DIGEST_SECTIONS = ("Top news", "New releases", "Also worth knowing", "Deck impact", "Run note")
# Flags that mark an item as not confirmed on an opened page
# Deck impact lists only items that may change the deck
DECK_NO_CHANGE = re.compile(r"\b(?:likely )?no change\b", re.I)
UNVERIFIED_FLAG = re.compile(r"\bunverified\b|headline only|snippet only|paywalled", re.I)


class DigestParser(HTMLParser):
    """Collects every link, every <li> (text, links and the section it sits in)
    and all visible text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.items, self.text = [], [], []
        self.section = None
        self._li_depth = 0
        self._li = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script", "title"):
            self._skip += 1
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
            if self._li is not None:
                self._li["links"].append(a["href"])
        if tag == "br" and self._li is not None:
            self._li["text"] += " "
            self._li["br"] = True
        if tag == "li":
            self._li_depth += 1
            if self._li_depth == 1:
                self._li = {"text": "", "first": "", "br": False, "links": [], "section": self.section}

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self._skip -= 1
        if tag == "li":
            self._li_depth -= 1
            if self._li_depth == 0 and self._li is not None:
                self._li["text"] = re.sub(r"\s+", " ", self._li["text"]).strip()
                self._li["first"] = re.sub(r"\s+", " ", self._li["first"]).strip()
                self.items.append(self._li)
                self._li = None

    def handle_data(self, data):
        if self._skip:
            return
        self.text.append(data)
        if self._li is None and data.strip() in DIGEST_SECTIONS:
            self.section = data.strip()
        if self._li is not None:
            self._li["text"] += data
            if not self._li["br"]:  # the story's own sentence: text before the first <br>
                self._li["first"] += data


def cmd_verify(args, cfg):
    _, news_path, _ = market_paths(args.market, cfg, args.week)
    digest = Path(args.digest)
    if not digest.is_absolute():
        digest = ROOT / digest
    p = DigestParser()
    p.feed(digest.read_text(encoding="utf-8"))
    week = read_csv(news_path)
    by_link = {normalize_link(r["link"]): r for r in week}
    errors, warnings = [], []

    for href in p.links:
        if href.startswith("mailto:"):
            continue
        if normalize_link(href) not in by_link:
            errors.append(f"Link not in the collector's results (made up?): {href}")
            log.error("MADE-UP LINK %s", href)

    for item in p.items:
        label = item["text"][:70]
        if item["text"].endswith("."):
            errors.append(f"Bullet ends with a full stop: {label}")
        if item["section"] == "New releases" and UNVERIFIED_FLAG.search(item["text"]):
            errors.append(f"Unverified item in New releases (open it or move it to "
                          f"Also worth knowing): {label}")
        if item["section"] == "Deck impact" and DECK_NO_CHANGE.search(item["text"]):
            errors.append(f"Deck impact item says no change (leave it out and count it in "
                          f"the run note): {label}")
        if not item["links"]:  # the run note uses <p>, so every <li> is a story
            errors.append(f"Bullet has no source link: {label}")
            continue
        for href in item["links"]:
            row = by_link.get(normalize_link(href))
            if row:
                short = row["source"].split(" (")[0]
                if short.lower() not in item["text"].lower() and not short.startswith("Government"):
                    warnings.append(f"Source name '{short}' not next to its link: {label}")

    full_text = " ".join(p.text)
    if "—" in full_text:
        errors.append("Em dash found")
    for m in sorted({m.group(0) for m in UNIT_WORDS.finditer(full_text)}):
        errors.append(f"Use B, M or T instead of '{m}'")

    for e in errors:
        say(f"ERROR   {e}", logging.ERROR)
    for w in warnings:
        say(f"WARNING {w}", logging.WARNING)
    say(f"Verify {digest.name}: {len(p.links)} links, {len(p.items)} bullets, "
        f"{len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


# ---------------------------------------------------------------- record

def cmd_record(args, cfg):
    if no_record():  # set by run_digest.py --no-record
        say("record skipped (no-record): news_history.csv not changed")
        return 0
    history_path, news_path, _ = market_paths(args.market, cfg, args.week)
    ensure_history(history_path)
    week = read_csv(news_path)
    week_links = {normalize_link(r["link"]) for r in week}
    included = set()
    for line in Path(args.included).read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            k = normalize_link(line.strip())
            if k not in week_links:
                say(f"Included link not in this week's file, not recorded: {line.strip()}", logging.ERROR)
                return 1
            included.add(k)

    history = read_csv(history_path)
    if any(h.get("digest_date") == args.digest_date for h in history):
        say(f"news_history.csv already has rows for digest {args.digest_date}; not recording twice. "
            f"To rebuild that digest, restore the backup made before it was recorded "
            f"(markets/{args.market}/history_backups/)", logging.ERROR)
        return 1
    backup_dir = history_path.parent / "history_backups"
    backup_dir.mkdir(exist_ok=True)
    backup = backup_dir / f"news_history_before_{args.digest_date}_{datetime.now():%H%M%S}.csv"
    backup.write_bytes(history_path.read_bytes())
    log.info("Backup saved: %s", backup)

    in_history = {normalize_link(h["link"]) for h in history}
    today = date.today().isoformat()
    new_rows, skipped = [], 0
    for r in week:
        k = normalize_link(r["link"])
        yes = k in included
        if k in in_history and not yes:
            skipped += 1
            continue
        new_rows.append({"date": r["date"], "source": r["source"], "title": r["title"],
                         "link": r["link"], "first_seen": today, "in_digest": "yes" if yes else "no",
                         "digest_date": args.digest_date if yes else ""})
        in_history.add(k)

    with open(history_path, "a", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=HISTORY_COLUMNS).writerows(new_rows)
    n_yes = sum(1 for r in new_rows if r["in_digest"] == "yes")
    say(f"{len(new_rows)} rows added to news_history.csv ({n_yes} in digest, "
        f"{len(new_rows) - n_yes} not); {skipped} already in history")
    return 0


# ---------------------------------------------------------------- main

def collector_runs(market, day):
    """Results of the collector runs started on one day, read from
    logs/collect_<market>_<YYYYMMDD>_<HHMMSS>.log: list of (time, ok, reason, failed_fetches, fetches)."""
    runs = []
    for path in sorted((ROOT / "logs").glob(f"collect_{market}_{day:%Y%m%d}_*.log")):
        text = path.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"Fetches ok=(\d+) failed=(\d+)", text)
        ok_n, fail_n = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        done = "=== collect_news done" in text
        reason = None
        if "OFFLINE: no internet access for" in text and "nothing collected" in text:
            reason = "offline, no internet for 3 hours"
        elif "Config error" in text:
            reason = "config error"
        elif "Every fetch failed" in text:
            reason = "every fetch failed"
        elif "Could not save CSV" in text:
            reason = "could not save the news file"
        elif "is locked" in text:
            reason = None  # saved to a _pending file instead; not a failure
        elif not done:
            reason = "stopped before finishing"
        runs.append((path.name[-10:-4], reason is None, reason, fail_n, ok_n + fail_n))
    return runs


def collector_status(market, week_start, today=None, task_since=None):
    """One run-note line on the daily collector for the week (Sunday to Saturday):
    days it failed, days it did not run, days with some failed fetches.
    task_since: the config's collector_task_since, the day the market's scheduled
    collector task was created. Days with no run before it say "no scheduled task
    yet"; without it every day with no run says "PC off or task missed"."""
    today = today or date.today()
    if isinstance(task_since, str):
        task_since = date.fromisoformat(task_since)
    failed, missing, no_task, partial = [], [], [], []
    for i in range(7):
        day = week_start + timedelta(days=i)
        if day > today:
            break
        label = f"{day:%a} {day.day} {day:%b}"
        runs = collector_runs(market, day)
        if not runs:
            (no_task if task_since and day < task_since else missing).append(label)
        elif not any(ok for _, ok, _, _, _ in runs):
            failed.append(f"{label} ({runs[-1][2]})")
        else:
            good = [r for r in runs if r[1]]
            if good[-1][3]:
                partial.append(f"{label} ({good[-1][3]} of {good[-1][4]} fetches)")
    parts = []
    if failed:
        parts.append("failed on " + ", ".join(failed))
    if no_task:
        parts.append("did not run on " + ", ".join(no_task) + " (no scheduled task yet)")
    if missing:
        parts.append("did not run on " + ", ".join(missing) + " (PC off or task missed)")
    if partial:
        parts.append("some fetches failed on " + ", ".join(partial))
    return "Collector: " + ("; ".join(parts) if parts else "daily runs completed every day this week")


def cmd_collector_status(args, cfg):
    _, news_path, _ = market_paths(args.market, cfg, args.week)
    print(collector_status(args.market, date.fromisoformat(news_path.name[:10]),
                           task_since=cfg.get("collector_task_since")))
    return 0


STORY_SECTIONS = ("Top news", "New releases", "Also worth knowing")


def story_sentence(text):
    """A digest bullet's own sentence without its trailing source and flags:
    '... NIS 200M of credit (TheMarker (unverified, headline only))' -> '... NIS 200M of credit'.
    Brackets that are part of the fact, e.g. '(three-month average, August to October)'
    in the middle or '(from 17.6%)' at the end, stay."""
    text = re.sub(r"^Update:\s*", "", text.strip())
    while text.endswith(")"):
        depth, i = 0, len(text) - 1
        for i in range(len(text) - 1, -1, -1):
            depth += {")": 1, "(": -1}.get(text[i], 0)
            if depth == 0:
                break
        inner = text[i + 1:i + 3]
        # a source bracket starts with a capitalised name: (Globes ..., (Jerusalem Post)
        if i == 0 or not re.match(r"[A-Z]", inner):
            break
        text = text[:i].rstrip()
    return text.rstrip(" ;,")


def covered_stories(market, week_start, n=4, today=None):
    """(digest dates, lines) for the last n digests dated before the end of the covered
    week, skipping a digest dated today (a rebuild never compares with itself) and test
    digests (digests/test/ is not searched, and a no-record digest left in digests/ is
    skipped)."""
    today = (today or date.today()).isoformat()
    upper = (week_start + timedelta(days=7)).isoformat()
    ddir = ROOT / "markets" / market / "digests"
    dates = sorted(p.name[:10] for p in ddir.glob("*_digest.html")
                   if p.name[:10] < upper and p.name[:10] != today and not is_test_digest(p))[-n:]
    lines = []
    for d in dates:
        dp = DigestParser()
        dp.feed((ddir / f"{d}_digest.html").read_text(encoding="utf-8"))
        for item in dp.items:
            if item["section"] in STORY_SECTIONS:
                lines.append(f"{d} | {item['section']} | {story_sentence(item['first'])}")
    return dates, lines


def cmd_covered(args, cfg):
    _, news_path, _ = market_paths(args.market, cfg, args.week)
    dates, lines = covered_stories(args.market, date.fromisoformat(news_path.name[:10]), args.digests)
    if not dates:
        print("Stories covered in earlier digests: none (no earlier digest)")
        return 0
    print(f"Stories covered in the last {len(dates)} digest(s) ({', '.join(dates)}): {len(lines)}")
    for ln in lines:
        print(ln)
    return 0


def previous_week_start(cfg, today=None):
    """Start of the last complete week (Sunday to Saturday with week_start: sunday).
    On Sunday 6 Dec 2026 that is Sunday 29 Nov 2026."""
    today = today or date.today()
    return week_start_date(today, cfg.get("week_start", "monday")) - timedelta(days=7)


def cmd_week(args, cfg):
    """Prints the start date of the week the weekly digest covers: the last complete week."""
    print(previous_week_start(cfg).isoformat())
    return 0


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Repeat check, digest check and history log.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "verify", "record", "collector-status", "covered"):
        sp = sub.add_parser(name)
        sp.add_argument("--market", required=True)
        sp.add_argument("--week", help="week start date YYYY-MM-DD (default: current week)")
        if name == "covered":
            sp.add_argument("--digests", type=int, default=4, help="how many earlier digests (default 4)")
        if name == "verify":
            sp.add_argument("--digest", required=True, help="path to the digest HTML")
        if name == "record":
            sp.add_argument("--digest-date", required=True)
            sp.add_argument("--included", required=True, help="text file, one digest link per line")
    wp = sub.add_parser("week", help="print the start date of the last complete week")
    wp.add_argument("--market", required=True)
    args = ap.parse_args()

    if args.cmd == "week":
        try:
            return cmd_week(args, load_config(args.market))
        except Exception as exc:
            print(f"Config error: {exc}")
            return 1
    setup_logging(args.market, args.cmd)
    try:
        cfg = load_config(args.market)
    except Exception as exc:
        say(f"Config error: {exc}", logging.ERROR)
        return 1
    return {"check": cmd_check, "verify": cmd_verify, "record": cmd_record,
            "collector-status": cmd_collector_status, "covered": cmd_covered}[args.cmd](args, cfg)


if __name__ == "__main__":
    sys.exit(main())
