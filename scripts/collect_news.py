"""
collect_news.py - free news collector for the market intelligence agent.

No Claude API, no API keys, no paid services. Uses only:
  1. RSS feeds listed in the market's config.yaml (rss_feeds)
  2. Google News RSS search for the config's Hebrew and English keywords and the
     Hebrew player names in key_players_he (those with a 'search' term),
     keeping only results whose publisher domain is in source_domains
  3. Google News "site:" queries listed in google_news_site_queries

With en_title_filter: true, English Google News results are kept only if the
title holds all words of a config keyword or key player name (any order,
word forms ignored: plurals, possessives, -ing/-er/-ation forms).

Usage (Windows):
    py scripts/collect_news.py --market israeli-credit
    py scripts/collect_news.py --market israeli-credit --lookback-days 3

Built for daily runs: each item goes into the file of the week it is dated in
(Sunday to Saturday with week_start: sunday)
    markets/<id>/news/<week start date>_news.csv
so a Saturday-night story found on Sunday still lands in Saturday's week.
Anything already in those week files (or the week before) is skipped.
It never reads or writes news_history.csv.

If the PC is offline at the start, it checks again every 30 minutes for up to
3 hours, then exits with code 4 and an "OFFLINE" line in its log (the digest's
run note reports it).

After collecting, it runs the catch-up (run_digest.py): a digest that was built
but not sent, and alerts that could not be sent (logs/ALERT_NOT_SENT_*.txt), are
sent now. --no-catch-up skips that (tests, manual runs).

Exit codes: 0 ok, 1 config/setup error, 2 every fetch failed, 3 CSV could not be saved,
            4 offline for 3 hours (nothing collected).

Packages:  py -m pip install feedparser requests pyyaml
"""

import argparse
import calendar
import csv
import logging
import os
import re
import sys
import time
import urllib.parse as up
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    import feedparser
    import requests
    import yaml
except ImportError as exc:  # clear message instead of a traceback
    print(f"Missing package: {exc.name}. Run: py -m pip install feedparser requests pyyaml")
    sys.exit(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import netcheck  # noqa: E402
import winconsole  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
COLUMNS = ["date", "source", "title", "link", "language", "keyword_matched"]
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130 Safari/537.36")
HEBREW_RE = re.compile(r"[֐-׿]")
TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                   "fbclid", "gclid", "ref", "oc", "partner", "cmpid"}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
GN_PAUSE_SECONDS = 1.0  # polite gap between Google News requests
OFFLINE_RETRY_SECONDS = 30 * 60   # offline at the start: check again every 30 minutes
OFFLINE_MAX_SECONDS = 3 * 60 * 60  # ...for up to 3 hours

log = logging.getLogger("collect_news")


# ---------------------------------------------------------------- setup

def setup_logging(market_id: str) -> Path:
    logs_dir = ROOT / "logs"
    logs_dir.mkdir(exist_ok=True)
    log_path = logs_dir / f"collect_{market_id}_{datetime.now():%Y%m%d_%H%M%S}.log"
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    return log_path


def load_config(market_id: str) -> dict:
    path = ROOT / "markets" / market_id / "config.yaml"
    if not path.exists():
        raise FileNotFoundError(f"No config at {path}")
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for key in ("keywords", "source_domains"):
        if not cfg.get(key):
            raise ValueError(f"config.yaml is missing '{key}'")
    for theme, langs in cfg["keywords"].items():
        bad = set(langs or {}) - set(KEYWORD_LANGUAGES)
        if bad:
            raise ValueError(f"keywords: theme '{theme}' has language(s) {sorted(bad)}; "
                             f"supported: {', '.join(KEYWORD_LANGUAGES)}")
    unknown = set(cfg.get("region_title_sources") or []) - set(cfg["source_domains"])
    if unknown:
        raise ValueError(f"region_title_sources: {sorted(unknown)} are not in source_domains")
    for lang, edition in (cfg.get("google_news_editions") or {}).items():
        if lang not in KEYWORD_LANGUAGES or not all(k in (edition or {}) for k in ("hl", "gl", "ceid")):
            raise ValueError(f"google_news_editions: '{lang}' needs hl, gl and ceid "
                             f"(languages: {', '.join(KEYWORD_LANGUAGES)})")
    for name, spec in (cfg.get("key_players_he") or {}).items():
        if not isinstance(spec, dict) or not isinstance(spec.get("match"), list) or not spec["match"]:
            raise ValueError(f"key_players_he: '{name}' needs a 'match' list")
        if "search" in spec and not isinstance(spec["search"], str):
            raise ValueError(f"key_players_he: '{name}' search must be one text value")
    return cfg


# ---------------------------------------------------------------- helpers

def entry_datetime(entry):
    """Feed entry time as a local naive datetime, or None if the feed gives none."""
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return None
    return datetime.fromtimestamp(calendar.timegm(t))


def normalize_link(url: str) -> str:
    """Key for duplicate checks only; the stored link is always the original."""
    p = up.urlsplit(url.strip())
    query = [(k, v) for k, v in up.parse_qsl(p.query, keep_blank_values=True)
             if k.lower() not in TRACKING_PARAMS]
    path = p.path.rstrip("/") or "/"
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return up.urlunsplit(("", host, path, up.urlencode(query), ""))


def normalize_title(title: str) -> str:
    t = title.lower().replace("״", '"').replace("׳", "'")
    t = re.sub(r"[^\w֐-׿]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def language_of(text: str) -> str:
    return "he" if HEBREW_RE.search(text) else "en"


def strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text or "")


def domain_to_source(host: str, source_domains: dict):
    host = host.lower().split(":")[0]
    for source, domains in source_domains.items():
        for d in domains:
            d = d.lower()
            if host == d or host.endswith("." + d) or (d.startswith("www.") and host == d[4:]):
                return source
    return None


HE_LETTER = "א-ת"   # Hebrew letters א to ת, final forms included
HE_PREFIX = "ובהלמשכ"          # one-letter prefixes: ו ה ב ל מ ש כ


def hebrew_name_pattern(term: str):
    """Whole-word pattern for a Hebrew player name. Up to three prefix letters may
    come before it (ו, ה, ב, ל, מ, ש, כ: "ולבנק לאומי"), but no other letters before
    or after it, so "טריא" does not match "טריאתלון" and "בנק ישראל" does not match
    "בנק ישראלי". Words may be split by spaces or a hyphen ("מזרחי-טפחות").
    A name starting with ה also matches when a prefix ב/ל/כ replaces that ה
    ("בבנק הבינלאומי", "לבנק הבינלאומי").
    A name in Latin letters ("MAX") is matched case-sensitively as a whole word,
    with or without a Hebrew prefix and hyphen ("ב-MAX", "בMAX"), so "IMAX",
    "Maximum" or "max" do not count."""
    if re.search(r"[A-Za-z]", term):
        body = r"\s+".join(re.escape(w) for w in term.split())
        edge = rf"A-Za-z0-9{HE_LETTER}"
        return re.compile(rf"(?<![{edge}])(?:[{HE_PREFIX}]{{1,3}}-?)?{body}(?![{edge}])")
    words = [re.escape(w) for w in re.split(r"[\s\-]+", term.strip()) if w]
    body = r"[\s\-]+".join(words)
    prefix = f"[{HE_PREFIX}]{{0,3}}"
    if term.startswith("ה"):
        body = r"(?:ה|(?<=[בלכ]))" + body[1:]
    return re.compile(rf"(?<![{HE_LETTER}]){prefix}{body}(?![{HE_LETTER}])")


class KeywordMatcher:
    """Finds config keywords and Hebrew player names in text.
    Hebrew keywords: substring (handles prefixes like ה/ב/ל).
    Hebrew player names (key_players_he match terms): whole word, prefixes allowed.
    English: whole word, case-insensitive. Text inside exclude_phrases is ignored."""

    def __init__(self, keywords: dict, exclude_phrases, players_he: dict = None):
        self.he, self.en = [], []
        for theme in keywords.values():
            self.he += theme.get("he") or []
            self.en += theme.get("en") or []
        self.exclude = [p.lower() for p in (exclude_phrases or [])]
        self.en_patterns = [(k, re.compile(r"\b" + re.escape(k.lower()) + r"\b")) for k in self.en]
        self.he_players = [(term, hebrew_name_pattern(term))
                           for term in player_match_terms(players_he)]

    def _clean(self, text: str) -> str:
        t = text.lower().replace("״", '"')
        for phrase in self.exclude:
            t = t.replace(phrase, " ")
        return t

    def find(self, text: str):
        t = self._clean(text)
        found = [k for k in self.he if k.replace("״", '"').lower() in t]
        found += [k for k, pat in self.en_patterns if pat.search(t)]
        # player names keep the original case (Latin names such as "MAX" must be in capitals)
        raw = text.replace("״", '"')
        for phrase in self.exclude:
            raw = re.sub(re.escape(phrase), " ", raw, flags=re.I)
        found += [k for k, pat in self.he_players if pat.search(raw)]
        return list(dict.fromkeys(found))


def player_match_terms(players_he: dict):
    """All 'match' terms from key_players_he, in config order."""
    terms = []
    for spec in (players_he or {}).values():
        terms += (spec or {}).get("match") or []
    return list(dict.fromkeys(terms))


def player_search_terms(players_he: dict):
    """The 'search' terms from key_players_he (players without one are match-only)."""
    return [spec["search"] for spec in (players_he or {}).values() if (spec or {}).get("search")]


# ---------------------------------------------------------------- English title filter

WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?['’]?")


# English word-form endings (grammar, the same for every market), longest first:
# competition/competitor/competitive -> compet, installation/installer -> install,
# regulation/regulator -> regul, lending/lender -> lend
WORD_FORM_SUFFIXES = ("atory", "ations", "ation", "ators", "ator", "ating", "ated", "ates", "ate",
                      "itions", "ition", "itive",
                      "ative", "itors", "itor", "ions", "ion", "ive", "ory", "ors", "ing",
                      "ers", "or", "er", "ed")
MIN_STEM = 3


def stem(word: str) -> str:
    """Reduce an English word to a shared base so word forms match: plurals and
    possessives (projects' -> project), -ing/-er/-ation forms (installing, installer,
    installation -> install), rates/rated -> rat. Light rules, no packages."""
    w = word.lower().replace("’", "'")
    if w.endswith("'s"):
        w = w[:-2]
    w = w.rstrip("'")
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for suffix in WORD_FORM_SUFFIXES:
        if w.endswith(suffix) and len(w) - len(suffix) >= MIN_STEM:
            w = w[: -len(suffix)]
            break
    if len(w) > MIN_STEM and w.endswith("e"):
        w = w[:-1]  # rate/rating/rated -> rat, merge/merger -> merg
    return w


def words_of(text: str):
    """(stem, original word) pairs; hyphenated words are split (state-guaranteed)."""
    return [(stem(w), w) for w in WORD_RE.findall(text.replace("-", " "))]


class TitleFilter:
    """Keeps an English title if it holds every word of some config keyword or key
    player name, in any order, ignoring plurals and possessives. Player-name words
    must be capitalised in the title, so "max", "cal" or "discount" as ordinary
    words do not count. Text inside exclude_phrases is ignored."""

    def __init__(self, keywords: dict, key_players: dict, exclude_phrases):
        self.exclude = [p.lower() for p in (exclude_phrases or [])]
        self.keywords = []
        for theme in keywords.values():
            for k in theme.get("en") or []:
                self.keywords.append((k, {s for s, _ in words_of(k)}))
        self.players = []
        for group in (key_players or {}).values():
            for name in group:
                aliases = [re.sub(r"\s*\(.*?\)", "", name)] + re.findall(r"\((.*?)\)", name)
                for alias in aliases:
                    pairs = words_of(alias)
                    if pairs:
                        # capitalised words in the name (Bank, Israel) must be capitalised in
                        # the title; lowercase ones (of) may appear in any case
                        cap = {s for s, w in pairs if w[:1].isupper()}
                        low = {s for s, w in pairs if not w[:1].isupper()}
                        self.players.append((name, cap, low))

    def matches(self, title: str):
        t = title
        for phrase in self.exclude:
            t = re.sub(re.escape(phrase), " ", t, flags=re.I)
        pairs = words_of(t)
        all_stems = {s for s, _ in pairs}
        cap_stems = {s for s, w in pairs if w[:1].isupper()}
        hits = [k for k, need in self.keywords if need and need <= all_stems]
        hits += [p for p, cap, low in self.players
                 if (cap or low) and cap <= cap_stems and low <= all_stems]
        return list(dict.fromkeys(hits))


# ---------------------------------------------------------------- fetching

class Fetcher:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.ok = 0
        self.failed = 0

    def get_feed(self, url: str, label: str):
        """Returns parsed feed or None. One retry on network error or 5xx/429."""
        for attempt in (1, 2):
            try:
                r = self.session.get(url, timeout=25)
                if r.status_code in (429, 500, 502, 503, 504) and attempt == 1:
                    wait = 20 if r.status_code == 429 else 5  # 429 = rate limited
                    log.warning("%s: HTTP %s, retrying in %ss", label, r.status_code, wait)
                    time.sleep(wait)
                    continue
                if r.status_code != 200:
                    log.error("%s: HTTP %s %s", label, r.status_code, url)
                    self.failed += 1
                    return None
                feed = feedparser.parse(r.content)
                if feed.bozo and not feed.entries:
                    log.error("%s: not a valid feed (%s)", label, feed.get("bozo_exception"))
                    self.failed += 1
                    return None
                self.ok += 1
                return feed
            except requests.RequestException as exc:
                if attempt == 1:
                    log.warning("%s: %s, retrying in 5s", label, type(exc).__name__)
                    time.sleep(5)
                    continue
                log.error("%s: %s: %s", label, type(exc).__name__, exc)
                self.failed += 1
                return None
        return None


# Google News edition per keyword language; a market can set its own in
# google_news_editions (e.g. a different country's edition for English)
DEFAULT_EDITIONS = {"he": {"hl": "iw", "gl": "IL", "ceid": "IL:iw"},
                    "en": {"hl": "en-US", "gl": "US", "ceid": "US:en"}}
KEYWORD_LANGUAGES = ("he", "en")  # keyword lists the matcher understands


def gn_url(query: str, lang: str, lookback_days: int, editions=None) -> str:
    params = {"q": f"{query} when:{lookback_days}d"}
    edition = (editions or {}).get(lang) or DEFAULT_EDITIONS[lang]
    params.update(hl=edition["hl"], gl=edition["gl"], ceid=edition["ceid"])
    return "https://news.google.com/rss/search?" + up.urlencode(params)


def build_query(keyword: str, lang: str, suffix: str, exclude_phrases) -> str:
    kw = keyword.replace('"', "״")  # a bare " would break Google's phrase syntax
    q = f'"{kw}"' if " " in kw else kw
    if lang == "en" and suffix:
        q = f"{q} {suffix}"
    for phrase in exclude_phrases or []:
        if keyword.lower() in phrase.lower():
            q += f' -"{phrase}"'
    return q


def region_title_rule(cfg):
    """(set of sources, regex) for region_title_sources: titles from these international
    sources must name the region (en_query_suffix, e.g. Israel / Israeli / Israelis)."""
    names = set(cfg.get("region_title_sources") or [])
    suffix = (cfg.get("en_query_suffix") or "").strip()
    if not names or not suffix:
        return set(), None
    return names, re.compile(rf"\b{re.escape(suffix)}(?:i|is)?\b", re.I)


def collect_rss(cfg, fetcher, matcher, since, stats):
    rows = []
    suffix = (cfg.get("en_query_suffix") or "").lower()
    region_sources, region_re = region_title_rule(cfg)
    for feed_cfg in cfg.get("rss_feeds") or []:
        name, source, keep = feed_cfg["name"], feed_cfg["source"], feed_cfg.get("keep", "keyword")
        feed = fetcher.get_feed(feed_cfg["url"], f"RSS {name}")
        st = stats.setdefault(source, {"found": 0, "kept": 0})
        if feed is None:
            continue
        found = kept = undated = 0
        for e in feed.entries:
            title, link = (e.get("title") or "").strip(), (e.get("link") or "").strip()
            if not title or not link:
                continue
            dt = entry_datetime(e)
            if dt is None:
                undated += 1
                continue
            if dt < since:
                continue
            found += 1
            text = f"{title} {strip_html(e.get('summary', ''))}"
            matched = matcher.find(text)
            if keep == "keyword" and not matched:
                continue
            # keyword_region: a keyword match and the en_query_suffix word (e.g. "Israel");
            # keyword_israel is the old name of the same rule
            if keep in ("keyword_region", "keyword_israel") and (not matched or suffix not in text.lower()):
                continue
            if source in region_sources and not region_re.search(title):
                continue  # international source: the title must name the region
            kept += 1
            rows.append({"date": dt, "source": source, "title": title, "link": link,
                         "language": language_of(title), "keywords": set(matched), "origin": "rss"})
        st["found"] += found
        st["kept"] += kept
        log.info("RSS %-32s entries=%3d in_window=%3d kept=%3d%s", name, len(feed.entries), found, kept,
                 f" undated_skipped={undated}" if undated else "")
    return rows


def collect_google_news(cfg, fetcher, since, lookback_days, stats, dropped_domains, title_log):
    rows = []
    region_sources, region_re = region_title_rule(cfg)
    region_dropped = {}
    title_filter = None
    if cfg.get("en_title_filter"):
        title_filter = TitleFilter(cfg["keywords"], cfg.get("key_players"), cfg.get("exclude_phrases"))
    domains = cfg["source_domains"]
    suffix = cfg.get("en_query_suffix") or ""
    editions = cfg.get("google_news_editions") or DEFAULT_EDITIONS
    exclude = cfg.get("exclude_phrases") or []
    searches = []
    for theme in cfg["keywords"].values():
        for kw in theme.get("he") or []:
            searches.append((kw, "he", build_query(kw, "he", suffix, exclude)))
        for kw in theme.get("en") or []:
            searches.append((kw, "en", build_query(kw, "en", suffix, exclude)))
    for term in player_search_terms(cfg.get("key_players_he")):
        searches.append((term, "he", build_query(term, "he", suffix, exclude)))
    pause = float(cfg.get("gn_pause_seconds", GN_PAUSE_SECONDS))
    for site in cfg.get("google_news_site_queries") or []:
        for lang in editions:
            searches.append(("", lang, f"site:{site}"))

    for kw, lang, query in searches:
        label = f"GN [{lang}] {query}"
        feed = fetcher.get_feed(gn_url(query, lang, lookback_days, editions), label)
        time.sleep(pause)
        if feed is None:
            continue
        kept = 0
        for e in feed.entries:
            title, link = (e.get("title") or "").strip(), (e.get("link") or "").strip()
            src = e.get("source") or {}
            host = up.urlsplit(src.get("href", "")).netloc
            if not title or not link or not host:
                continue
            dt = entry_datetime(e)
            if dt is None or dt < since:
                continue
            source = domain_to_source(host, domains)
            if source is None:
                dropped_domains[host] = dropped_domains.get(host, 0) + 1
                continue
            # Google appends " - Publisher" to titles; the source column already says it
            pub = (src.get("title") or "").strip()
            if pub and title.endswith(" - " + pub):
                title = title[: -len(pub) - 3].strip()
            if source in region_sources and not region_re.search(title):
                region_dropped[source] = region_dropped.get(source, 0) + 1
                continue  # international source: the title must name the region
            if any(p.lower() in title.lower() for p in exclude) and kw and \
                    any(kw.lower() in p.lower() for p in exclude):
                continue  # e.g. "prime" hit that is really "Prime Minister"
            hits = []
            if title_filter and lang == "en" and kw:
                hits = title_filter.matches(title)
                title_log.append((source, title, hits))
                if not hits:
                    continue
            kept += 1
            st = stats.setdefault(source, {"found": 0, "kept": 0})
            st["found"] += 1
            st["kept"] += 1
            rows.append({"date": dt, "source": source, "title": title, "link": link,
                         "language": language_of(title),
                         # English rows record what the title matched (keywords or players)
                         "keywords": set(hits) if hits else ({kw} if kw else set()),
                         "origin": "google_news"})
        log.info("%-60s results=%3d kept=%3d", label, len(feed.entries), kept)
    if region_sources:
        log.info("Region title rule (%s): dropped %s", ", ".join(sorted(region_sources)),
                 ", ".join(f"{k} {v}" for k, v in sorted(region_dropped.items())) or "none")
    return rows


# ---------------------------------------------------------------- week files and dedupe

def week_start_date(today, week_start: str):
    idx = WEEKDAYS.index((week_start or "monday").lower())
    return today - timedelta(days=(today.weekday() - idx) % 7)


def read_week_file(path: Path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def dedupe(rows):
    """Merge rows with the same link or same title. Prefer the direct RSS link."""
    rows = sorted(rows, key=lambda r: (r["origin"] != "rss", r["date"]))
    by_link, by_title, unique = {}, {}, []
    for r in rows:
        lk, tk = normalize_link(r["link"]), normalize_title(r["title"])
        hit = by_link.get(lk) or by_title.get(tk)
        if hit is not None:
            hit["keywords"] |= r["keywords"]
            continue
        by_link[lk] = r
        by_title[tk] = r
        unique.append(r)
    return unique


def write_csv(path: Path, rows) -> Path:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    for attempt in range(3):
        try:
            os.replace(tmp, path)
            return path
        except PermissionError:  # usually the file is open in Excel
            time.sleep(3)
    fallback = path.with_name(path.stem + f"_pending_{datetime.now():%H%M%S}.csv")
    os.replace(tmp, fallback)
    log.error("%s is locked (open in Excel?). Saved to %s instead", path.name, fallback.name)
    return fallback


# ---------------------------------------------------------------- main

def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Collect a market's news from free RSS sources.")
    ap.add_argument("--market", required=True, help="market id, e.g. israeli-credit")
    ap.add_argument("--lookback-days", type=int, help="override lookback_days from config")
    ap.add_argument("--no-catch-up", action="store_true",
                    help="do not send a pending digest or unsent alerts after collecting")
    ap.add_argument("--simulate-offline", choices=["always", "once"], help=argparse.SUPPRESS)
    ap.add_argument("--offline-wait-seconds", type=int, help=argparse.SUPPRESS)
    args = ap.parse_args()

    winconsole.errors_to_log_if_no_console(ROOT / "logs")
    quick_edit = winconsole.disable_quick_edit()
    log_path = setup_logging(args.market)
    log.info("=== collect_news start: market=%s", args.market)
    log.info("Console: %s", quick_edit)
    try:
        cfg = load_config(args.market)
    except Exception as exc:
        log.error("Config error: %s", exc)
        print(f"Config error: {exc}")
        return 1

    # Offline at the start: check again every 30 minutes, for up to 3 hours
    interval = args.offline_wait_seconds or OFFLINE_RETRY_SECONDS
    max_wait = interval * (OFFLINE_MAX_SECONDS // OFFLINE_RETRY_SECONDS)
    check = netcheck.offline_checker(args.simulate_offline) if args.simulate_offline else None
    if not netcheck.wait_for_internet(*netcheck.NEWS, interval, max_wait, log, check=check):
        log.error("OFFLINE: no internet access for %s; nothing collected", netcheck._fmt(max_wait))
        print(f"ERROR: offline, no internet access for {netcheck._fmt(max_wait)}. See {log_path}")
        return 4

    lookback = args.lookback_days or int(cfg.get("lookback_days", 7))
    now = datetime.now()
    since = now - timedelta(days=lookback)
    log.info("Window: %s to %s (%d days)", since.strftime("%Y-%m-%d %H:%M"), now.strftime("%Y-%m-%d %H:%M"), lookback)

    news_dir = ROOT / "markets" / args.market / "news"
    news_dir.mkdir(parents=True, exist_ok=True)
    ws = cfg.get("week_start", "monday")

    def week_path(day):
        return news_dir / f"{week_start_date(day, ws):%Y-%m-%d}_news.csv"

    fetcher = Fetcher()
    matcher = KeywordMatcher(cfg["keywords"], cfg.get("exclude_phrases"), cfg.get("key_players_he"))
    stats, dropped_domains = {}, {}

    rows = collect_rss(cfg, fetcher, matcher, since, stats)
    title_log = []
    rows += collect_google_news(cfg, fetcher, since, lookback, stats, dropped_domains, title_log)
    log.info("Fetches ok=%d failed=%d", fetcher.ok, fetcher.failed)

    # English title filter report (one line per unique title)
    seen = {}
    for source, title, hits in title_log:
        seen.setdefault((source, title), hits)
    n_keep = sum(1 for h in seen.values() if h)
    log.info("English title filter: %d unique titles checked, %d kept, %d dropped",
             len(seen), n_keep, len(seen) - n_keep)
    for (source, title), hits in sorted(seen.items(), key=lambda x: not x[1]):
        log.info("  %s %s | %s%s", "KEEP" if hits else "DROP", source, title,
                 f"  [{'; '.join(hits)}]" if hits else "")

    if fetcher.ok == 0:
        log.error("Every fetch failed; no file written")
        print(f"ERROR: every fetch failed. See {log_path}")
        return 2

    found_raw = len(rows)
    rows = dedupe(rows)

    # Each item belongs to the week file of its own date. Skip what those week
    # files, or the week before the earliest of them, already hold.
    paths = {week_path(r["date"].date()) for r in rows} | {week_path(now.date())}
    earliest = min(date.fromisoformat(p.name[:10]) for p in paths)
    paths.add(week_path(earliest - timedelta(days=7)))
    existing = {p: read_week_file(p) for p in paths}
    seen_links, seen_titles = set(), set()
    for file_rows in existing.values():
        for r in file_rows:
            seen_links.add(normalize_link(r["link"]))
            seen_titles.add(normalize_title(r["title"]))
    new_rows = [r for r in rows if normalize_link(r["link"]) not in seen_links
                and normalize_title(r["title"]) not in seen_titles]

    out = [{"date": r["date"].strftime("%Y-%m-%d"), "source": r["source"], "title": r["title"],
            "link": r["link"], "language": r["language"],
            "keyword_matched": "; ".join(sorted(k for k in r["keywords"] if k))} for r in new_rows]
    by_file = {}
    for r in out:
        by_file.setdefault(week_path(date.fromisoformat(r["date"])), []).append(r)
    by_file.setdefault(week_path(now.date()), [])  # the current week's file always exists
    written = []
    for path, add in sorted(by_file.items()):
        if not add and path.exists():
            continue
        all_rows = sorted(existing.get(path, []) + add, key=lambda r: r["date"], reverse=True)
        try:
            saved = write_csv(path, all_rows)
        except OSError as exc:
            log.error("Could not save CSV: %s", exc)
            print(f"ERROR: could not save CSV: {exc}")
            return 3
        written.append((saved, len(add), len(all_rows)))

    # ---- summary
    per_source_new = {}
    for r in out:
        per_source_new[r["source"]] = per_source_new.get(r["source"], 0) + 1
    all_sources = [s for group in (cfg.get("sources") or {}).values() for s in group]
    deck_only = set(cfg.get("deck_only_sources") or [])
    zero = [s for s in cfg["source_domains"] if stats.get(s, {}).get("kept", 0) == 0]

    log.info("Raw items=%d, after dedupe=%d, already in week files=%d, new=%d",
             found_raw, len(rows), len(rows) - len(new_rows), len(out))
    for s in sorted(cfg["source_domains"]):
        log.info("Source %-40s kept_this_run=%3d new=%3d", s, stats.get(s, {}).get("kept", 0), per_source_new.get(s, 0))
    log.info("Sources with zero results: %s", ", ".join(zero) or "none")
    top_dropped = sorted(dropped_domains.items(), key=lambda x: -x[1])[:15]
    log.info("Top domains dropped (not in config): %s", ", ".join(f"{d}({n})" for d, n in top_dropped))
    log.info("Deck-only sources (not collected): %s", ", ".join(sorted(deck_only)))
    for saved, n_new, n_all in written:
        log.info("Saved %d new rows to %s (file now has %d rows)", n_new, saved.name, n_all)
    log.info("=== collect_news done")

    for saved, n_new, n_all in written:
        print(f"Week file: {saved}  new rows {n_new} (file total {n_all})")
    print(f"New rows this run: {len(out)}")
    print(f"Fetches ok={fetcher.ok} failed={fetcher.failed}")
    print(f"Log: {log_path}")

    if args.no_catch_up:
        log.info("Catch-up: skipped (--no-catch-up)")
    else:
        log.info("Catch-up: loading")
        try:
            import run_digest  # here, not at the top: run_digest imports this module
            run_digest.catch_up(args.market, log)
        except Exception as exc:  # the catch-up must never spoil the collection
            log.error("Catch-up: result: failed before it could run: %s: %s", type(exc).__name__, exc)
    log.info("=== collect_news exit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
