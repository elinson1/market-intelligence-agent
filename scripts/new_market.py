"""
new_market.py - the mechanical steps of /new-market (.claude/commands/new-market.md).

/new-market drafts the whole config at once, has the checker review it and a test
digest, and stops with one report; nothing is final until Michael approves:

  start      py scripts/new_market.py start --market renewables --name "Renewable Energy Market"
             stops if markets/<id>/config.yaml exists and is final; creates (or resumes)
             markets/<id>/setup/draft.json
  draft      py scripts/new_market.py draft --market <id> --file markets/<id>/setup/config_draft.yaml
             every list in one file (keys: the list names below); validates them all and
             writes config.yaml with "setup_status: draft": run_digest.py runs only with
             --dry-run, and tasks and settings --apply refuse, until finalize. Run it again
             after each fix: it overwrites only a draft config
  check-round py scripts/new_market.py check-round --market <id> --kind config|digest
                 --findings markets/<id>/setup/checks/<kind>.r<N>.md
             records a checker round: the file's SHA-256 and the checker's Summary line
             (config: up to 3 rounds; digest: up to 3 test runs)
  report     py scripts/new_market.py report --market <id>
             the data for the final report: the checker's Summary line for every round,
             findings-file integrity, settings lines, domains that asked for permission
  finalize   py scripts/new_market.py finalize --market <id>
             only after Michael approves: removes setup_status from config.yaml and marks
             every list approved

The list-by-list commands (propose, approve, save) still work for a set-up by hand:
Claude proposes each list, Michael approves it; save writes markets/<id>/config.yaml
only when every list is approved.
  propose    py scripts/new_market.py propose --market <id> --list sources --file proposal.yaml
  approve    py scripts/new_market.py approve --market <id> --list sources [--file edited.yaml]
  status     py scripts/new_market.py status --market <id>        (each list and what is next)
  test-feeds py scripts/new_market.py test-feeds --market <id> --file feeds.yaml
             each candidate feed: HTTP status, items in the lookback window, items the draft
             keywords would keep (needs the keywords list approved), sample titles
  save       py scripts/new_market.py save --market <id>
             writes config.yaml (all lists approved, feeds approved) and the market folders
  summary    py scripts/new_market.py summary --market <id>       (per-source result of the
             latest collector run, sources with no results, top dropped domains)
  settings   py scripts/new_market.py settings --market <id> [--news-only] [--apply]
             the WebFetch allow-list lines for the market's source and deck-source domains
             that .claude/settings.json does not have yet; --apply adds them (after approval)
  tasks      py scripts/new_market.py tasks --market <id>
             PowerShell commands for the two scheduled tasks, staggered from the markets
             that already have tasks (printed only; Claude runs them after Michael's OK)

Lists, in the order they are proposed (each needs Michael's approval):
  sources, deck_sources, keywords, key_players, key_players_he (only if the keywords have
  Hebrew lists), metrics, new_releases_to_watch, digest, region, exclude_phrases
then, after the feed test: feeds (source_domains, rss_feeds, google_news_site_queries).
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
import findings as fnd  # noqa: E402

LISTS = ["sources", "deck_sources", "keywords", "key_players", "key_players_he", "metrics",
         "new_releases_to_watch", "digest", "region", "exclude_phrases", "feeds"]
DEFAULTS = {"lookback_days": 7, "repeat_check_weeks": 5, "repeat_title_similarity": 0.85,
            "en_title_filter": True, "gn_pause_seconds": 2, "deck_only_sources": []}
TASK_BASE = {"collector": (21, 0), "digest": (8, 0)}  # israeli-credit: daily 21:00, Sunday 08:00
TASK_STEP = {"collector": 15, "digest": 90}            # minutes between markets
DRAFT_LINE = "setup_status: draft"
CHECK_ROUNDS = {"config": 3, "digest": 3}             # checker rounds: config reviews, test digests
CHECK_MODES = {"config": "config", "digest": "test-digest"}


class SetupError(Exception):
    pass


def setup_dir(market):
    return ROOT / "markets" / market / "setup"


def load_draft(market):
    p = setup_dir(market) / "draft.json"
    if not p.exists():
        raise SetupError(f"no draft for '{market}'; run start first")
    return json.loads(p.read_text(encoding="utf-8"))


def save_draft(market, d):
    (setup_dir(market) / "draft.json").write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")


def hebrew_used(d):
    """Hebrew is searched when any approved keyword theme has Hebrew (he:) keywords."""
    kw = (d["lists"].get("keywords") or {}).get("value") or {}
    return any((langs or {}).get("he") for langs in kw.values())


def needed(d):
    """Lists still needed, in order (key_players_he only when the keywords use Hebrew)."""
    out = []
    for name in LISTS:
        if name == "key_players_he" and d["lists"].get("keywords", {}).get("status") in ("approved", "drafted") \
                and not hebrew_used(d):
            continue
        out.append(name)
    return out


# ---------------------------------------------------------------- validation of each list
def validate(name, v):
    def need(cond, msg):
        if not cond:
            raise SetupError(f"{name}: {msg}")
    if name == "sources":
        need(isinstance(v, dict) and v, "a map of groups to lists of source names")
        need(all(isinstance(x, list) and x for x in v.values()), "every group needs a list")
    elif name == "deck_sources":
        need(isinstance(v, list), "a list of {name, domain, use}")
        need(all(isinstance(x, dict) and x.get("name") and x.get("domain") for x in v),
             "every deck source needs a name and a domain")
    elif name == "keywords":
        need(isinstance(v, dict) and v, "a map of themes to {he: [...], en: [...]}")
        for t, langs in v.items():
            need(isinstance(langs, dict) and set(langs) <= {"he", "en"} and any(langs.values()),
                 f"theme '{t}' needs he and/or en lists (no other languages)")
    elif name == "key_players":
        groups = {g: x for g, x in (v or {}).items() if g != "_notes"} if isinstance(v, dict) else None
        need(groups and all(isinstance(x, list) and all(isinstance(n, str) for n in x) for x in groups.values()),
             "a map of groups to lists of names (plus optional _notes: {name: note})")
        need(isinstance(v.get("_notes", {}), dict), "_notes must be a map of player name to note")
    elif name == "key_players_he":
        need(isinstance(v, dict), "a map of player name to {search?, match: [...]}")
        need(all(isinstance(s, dict) and s.get("match") for s in v.values()), "every player needs match")
    elif name == "metrics":
        need(isinstance(v, dict) and v, "a map of metric to description")
        need("comparison" in v, "include 'comparison': the deck's country comparison metric")
    elif name == "new_releases_to_watch":
        need(isinstance(v, list) and v, "a list")
    elif name == "digest":
        need(isinstance(v, dict) and {"scope", "ranking", "results_groups", "currency"} <= set(v),
             "needs scope, ranking, results_groups and currency")
    elif name == "region":
        need(isinstance(v, dict) and {"market_region", "company_origin", "languages"} <= set(v),
             "needs market_region, company_origin and languages {search, write}")
    elif name == "exclude_phrases":
        need(isinstance(v, list), "a list (may be empty)")
    elif name == "feeds":
        need(isinstance(v, dict) and v.get("source_domains"), "needs source_domains")
        for f in v.get("rss_feeds") or []:
            need({"source", "name", "url"} <= set(f), "each feed needs source, name, url")
            need(f["source"] in v["source_domains"], f"feed source '{f['source']}' not in source_domains")


# ---------------------------------------------------------------- commands
def config_path(market):
    return ROOT / "markets" / market / "config.yaml"


def is_draft(market):
    """True while config.yaml is a /new-market draft that Michael has not approved."""
    p = config_path(market)
    if not p.exists():
        return False
    try:
        return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("setup_status") == "draft"
    except yaml.YAMLError:
        return False


def start(market, name):
    cfg = config_path(market)
    if cfg.exists() and not is_draft(market):
        raise SetupError(f"{cfg.relative_to(ROOT)} already exists: this market is set up. "
                         f"Use the options in CLAUDE.md (digest, update deck, edit config, schedule)")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", market):
        raise SetupError("market id: lower case letters, digits and hyphens (e.g. renewables)")
    setup_dir(market).mkdir(parents=True, exist_ok=True)
    p = setup_dir(market) / "draft.json"
    if p.exists():
        return load_draft(market)
    d = {"market_id": market, "market_name": name, "started": datetime.now().isoformat(timespec="seconds"),
         "lists": {n: {"status": "pending"} for n in LISTS}}
    save_draft(market, d)
    return d


def _read(path):
    text = Path(path).read_text(encoding="utf-8")
    return yaml.safe_load(text)


def propose(market, name, path):
    d = load_draft(market)
    if name not in LISTS:
        raise SetupError(f"unknown list '{name}'; lists: {', '.join(LISTS)}")
    order = needed(d)
    earlier = [n for n in order[:order.index(name)] if d["lists"][n]["status"] != "approved"]
    if earlier:
        raise SetupError(f"approve these first, one at a time: {', '.join(earlier)}")
    v = _read(path)
    validate(name, v)
    d["lists"][name] = {"status": "proposed", "value": v, "proposed": datetime.now().isoformat(timespec="seconds")}
    save_draft(market, d)
    return v


def approve(market, name, path=None):
    d = load_draft(market)
    item = d["lists"].get(name)
    if not item or item["status"] == "pending":
        raise SetupError(f"'{name}' has not been proposed yet")
    if path:  # Michael's edited version
        v = _read(path)
        validate(name, v)
        item["value"] = v
    item["status"] = "approved"
    item["approved"] = datetime.now().isoformat(timespec="seconds")
    save_draft(market, d)
    return item["value"]


def status(market):
    d = load_draft(market)
    order = needed(d)
    nxt = next((n for n in order if d["lists"][n]["status"] != "approved"), None)
    return {"market": market, "lists": {n: d["lists"][n]["status"] for n in order},
            "next": nxt, "ready_to_save": nxt is None}


def build_config(d, ok=("approved",)):
    L = {n: (d["lists"][n].get("value") if d["lists"][n]["status"] in ok else None) for n in LISTS}
    reg = L["region"]
    cfg = {"market_id": d["market_id"], "market_name": d["market_name"],
           "region": {"market_region": reg["market_region"], "company_origin": reg["company_origin"]},
           "languages": reg["languages"],
           "sources": L["sources"], "deck_sources": L["deck_sources"], "keywords": L["keywords"],
           "key_players": {g: x for g, x in L["key_players"].items() if g != "_notes"}}
    if L["key_players"].get("_notes"):  # notes on players for the deck and digest (not names to match)
        cfg["player_notes"] = L["key_players"]["_notes"]
    if L.get("key_players_he"):
        cfg["key_players_he"] = L["key_players_he"]
    cfg.update({"metrics": L["metrics"], "new_releases_to_watch": L["new_releases_to_watch"],
                "digest": L["digest"], "exclude_phrases": L["exclude_phrases"]})
    for k in ("en_query_suffix", "google_news_editions", "week_start"):
        if k in reg:
            cfg[k] = reg[k]
    cfg.setdefault("week_start", "sunday")
    cfg.update(DEFAULTS)
    feeds = L["feeds"]
    cfg["source_domains"] = feeds["source_domains"]
    cfg["rss_feeds"] = feeds.get("rss_feeds") or []
    if feeds.get("google_news_site_queries"):
        cfg["google_news_site_queries"] = feeds["google_news_site_queries"]
    if feeds.get("deck_only_sources"):  # sources checked by hand for the deck, not collected
        cfg["deck_only_sources"] = feeds["deck_only_sources"]
    return cfg


def save(market):
    st = status(market)
    if not st["ready_to_save"]:
        raise SetupError(f"not all lists are approved yet; next: {st['next']}")
    d = load_draft(market)
    cfg = build_config(d)
    search = [str(x).lower() for x in (cfg["languages"].get("search") or [])]
    if hebrew_used(d) and not any(x.startswith(("hebrew", "he")) for x in search):
        raise SetupError("the keywords have Hebrew lists but region.languages.search has no Hebrew")
    mdir = ROOT / "markets" / market
    path = mdir / "config.yaml"
    if path.exists():
        raise SetupError(f"{path.relative_to(ROOT)} exists; not overwriting")
    head = (f"# markets/{market}/config.yaml\n# Set up with /new-market; every list approved by Michael "
            f"({datetime.now():%d %b %Y}).\n# The agent searches only the sources listed here and never adds "
            f"sources by itself.\n\n")
    path.write_text(head + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    for sub in ("news", "digests", "deck/archive", "deck/work"):
        (mdir / sub).mkdir(parents=True, exist_ok=True)
    import collect_news
    collect_news.ROOT = ROOT
    collect_news.load_config(market)  # the collector's own checks
    return path


# ---------------------------------------------------------------- one-run set-up: draft, checks, finalize
def draft_all(market, path):
    """Every list from one file -> draft.json ("drafted") and config.yaml with setup_status: draft."""
    d = load_draft(market)
    v = _read(path)
    if not isinstance(v, dict):
        raise SetupError("the draft file must be a map of list name to its value")
    unknown = sorted(set(v) - set(LISTS))
    if unknown:
        raise SetupError(f"unknown lists {unknown}; lists: {', '.join(LISTS)}")
    for name in LISTS:  # validated before anything is stored
        if name in v:
            validate(name, v[name])
    for name in LISTS:
        if name in v:
            d["lists"][name] = {"status": "drafted", "value": v[name], "drafted": datetime.now().isoformat(timespec="seconds")}
    save_draft(market, d)  # a partial draft (e.g. before the feed test) is kept; config.yaml waits
    missing = [n for n in needed(d) if d["lists"][n]["status"] not in ("drafted", "approved")]
    if missing:
        raise SetupError(f"lists saved in setup/draft.json; config.yaml is written once every list is in. "
                         f"Missing: {missing}")
    cfg = build_config(d, ok=("approved", "drafted"))
    search = [str(x).lower() for x in (cfg["languages"].get("search") or [])]
    if hebrew_used(d) and not any(x.startswith(("hebrew", "he")) for x in search):
        raise SetupError("the keywords have Hebrew lists but region.languages.search has no Hebrew")
    out = config_path(market)
    if out.exists() and not is_draft(market):
        raise SetupError(f"{out.relative_to(ROOT)} exists and is final; not overwriting")
    d["draft_saved"] = datetime.now().isoformat(timespec="seconds")
    save_draft(market, d)
    head = (f"# markets/{market}/config.yaml\n# DRAFT from /new-market ({datetime.now():%d %b %Y %H:%M}): not "
            f"approved by Michael yet.\n# While setup_status is draft, run_digest.py runs only with --dry-run "
            f"and no task is created.\n\n{DRAFT_LINE}\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(head + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    for sub in ("news", "digests", "deck/archive", "deck/work"):
        (out.parent / sub).mkdir(parents=True, exist_ok=True)
    import collect_news
    old = collect_news.ROOT
    collect_news.ROOT = ROOT
    try:
        collect_news.load_config(market)  # the collector's own checks
    finally:
        collect_news.ROOT = old
    return out


def check_round(market, kind, findings):
    if kind not in CHECK_ROUNDS:
        raise SetupError(f"kind must be one of {list(CHECK_ROUNDS)}")
    if not is_draft(market):
        raise SetupError("checker rounds belong to a draft config (draft first; a final config is not re-checked here)")
    d = load_draft(market)
    checks = d.setdefault("checks", {}).setdefault(kind, [])
    probs = fnd.verify([c for v in d["checks"].values() for c in v], ROOT)
    if probs:
        raise SetupError("findings files changed:\n  " + "\n  ".join(probs))
    n = len(checks) + 1
    if n > CHECK_ROUNDS[kind]:
        raise SetupError(f"{kind}: {CHECK_ROUNDS[kind]} rounds used; stop and report to Michael")
    expected = setup_dir(market) / "checks" / f"{kind}.r{n}.md"
    if Path(findings).resolve() != expected.resolve():
        raise SetupError(f"save the checker's output verbatim as {expected.relative_to(ROOT).as_posix()} "
                         f"(round {n}), then pass that file")
    try:
        r = fnd.read_round(expected, ROOT, CHECK_MODES[kind], market, n)
    except fnd.FindingsError as exc:
        raise SetupError(str(exc))
    checks.append(r)
    save_draft(market, d)
    return r


def setup_report(market):
    d = load_draft(market)
    L = [f"# Set-up report data: {d['market_name']} ({market})", "",
         f"Config: markets/{market}/config.yaml | " + ("DRAFT (setup_status: draft; not approved)" if is_draft(market)
                                                      else "final"), ""]
    allc = [c for v in (d.get("checks") or {}).values() for c in v]
    probs = fnd.verify(allc, ROOT)
    L += ["## Findings files", ""] + ([f"- CHANGED OR MISSING: {x}" for x in probs] or
                                      ["- all findings files match the SHA-256 recorded at check-round"])
    L += ["", "## Checker rounds (the checker's own Summary line, quoted)", ""]
    for kind in CHECK_ROUNDS:
        for r in (d.get("checks") or {}).get(kind, []):
            L.append(f"- {kind} round {r['round']}: \"{r['summary']}\" ({r['file']})")
    if not allc:
        L.append("- none yet")
    for name, title in (("scope.yaml", "Michael's scope answers"), ("assumptions.md", "Assumptions taken mid-run")):
        f = setup_dir(market) / name
        L += ["", f"## {title} (setup/{name})", ""]
        L += [f.read_text(encoding="utf-8").rstrip()] if f.exists() else ["- none"]
    if config_path(market).exists():
        L += ["", "## settings.json lines for the weekly digest (news and official domains; Michael decides)", ""]
        L += [f'- "{x}",' for x in settings_lines(market, news_only=True)] or ["- none needed"]
    texts = []
    for f in [setup_dir(market) / "log.md", *sorted((setup_dir(market) / "checks").glob("*.md"))]:
        if f.exists():
            texts.append(f.read_text(encoding="utf-8", errors="replace"))
    pr = fnd.prompted(fnd.hosts_in(texts), ROOT)
    L += ["", "## Domains that asked for permission during the run (proposed allow lines, Michael decides)", ""]
    L += [f'- "{x}",' for x in pr["proposed"]] or ["- none"]
    if pr["local"]:
        L += ["", "Saved in .claude/settings.local.json by 'don't ask again' answers (active now; keep or remove):"]
        L += [f'- "{x}"' for x in pr["local"]]
    return "\n".join(L) + "\n"


def finalize(market):
    """After Michael's approval: config.yaml loses setup_status, every list is approved."""
    if not is_draft(market):
        raise SetupError(f"markets/{market}/config.yaml is not a draft")
    d = load_draft(market)
    probs = fnd.verify([c for v in (d.get("checks") or {}).values() for c in v], ROOT)
    if probs:
        raise SetupError("findings files changed:\n  " + "\n  ".join(probs))
    stamp = datetime.now().isoformat(timespec="seconds")
    for n in needed(d):
        if d["lists"][n]["status"] not in ("drafted", "approved"):
            raise SetupError(f"list '{n}' is {d['lists'][n]['status']}")
        d["lists"][n].update(status="approved", approved=stamp)
    p = config_path(market)
    text = p.read_text(encoding="utf-8")
    body = text.split(f"\n{DRAFT_LINE}\n", 1)
    if len(body) != 2:
        raise SetupError(f"'{DRAFT_LINE}' line not found in {p.relative_to(ROOT)}")
    head = (f"# markets/{market}/config.yaml\n# Set up with /new-market; approved by Michael in one report "
            f"({datetime.now():%d %b %Y}).\n# The agent searches only the sources listed here and never adds "
            f"sources by itself.\n")
    p.write_text(head + body[1], encoding="utf-8")
    d["finalized"] = stamp
    save_draft(market, d)
    return p


# ---------------------------------------------------------------- feeds, summary, settings, tasks
def test_feeds(market, path, fetch=None, lookback_days=7):
    import feedparser
    import collect_news as cn
    d = load_draft(market)
    kw = d["lists"]["keywords"]
    if kw["status"] not in ("approved", "drafted"):
        raise SetupError("approve or draft the keywords first (the test counts keyword matches)")
    he_players = (d["lists"].get("key_players_he") or {}).get("value")
    excl = (d["lists"].get("exclude_phrases") or {}).get("value") or []
    matcher = cn.KeywordMatcher(kw["value"], excl, he_players)
    feeds = _read(path)
    since = datetime.now() - timedelta(days=lookback_days)
    if fetch is None:
        import requests
        s = requests.Session()
        s.headers["User-Agent"] = cn.USER_AGENT

        def fetch(url):
            r = s.get(url, timeout=20)
            return r.status_code, r.content
    out = []
    for f in feeds:
        try:
            code, body = fetch(f["url"])
        except Exception as exc:
            out.append({**f, "status": f"error {type(exc).__name__}"})
            continue
        parsed = feedparser.parse(body)
        dated = [(cn.entry_datetime(e), e) for e in parsed.entries]
        recent = [e for dt, e in dated if dt and dt >= since]
        kept = [e for e in recent if matcher.find(f"{e.get('title', '')} {cn.strip_html(e.get('summary', ''))}")]
        newest = max((dt for dt, _ in dated if dt), default=None)
        out.append({**f, "status": code, "entries": len(parsed.entries), "recent": len(recent),
                    "kept": len(kept), "newest": newest.isoformat(timespec="minutes") if newest else None,
                    "samples": [e.get("title", "")[:110] for e in (kept or recent)[:3]]})
    return out


def summary(market):
    logs = sorted((ROOT / "logs").glob(f"collect_{market}_*.log"))
    if not logs:
        raise SetupError(f"no collector log for '{market}'; run py scripts/collect_news.py --market {market}")
    text = logs[-1].read_text(encoding="utf-8", errors="replace")
    per = re.findall(r"Source (.+?)\s+kept_this_run=\s*(\d+) new=\s*(\d+)", text)
    zero = re.search(r"Sources with zero results: (.*)", text)
    dropped = re.search(r"Top domains dropped \(not in config\): (.*)", text)
    fetches = re.search(r"Fetches ok=(\d+) failed=(\d+)", text)
    return {"log": logs[-1].name,
            "per_source": [{"source": s.strip(), "kept": int(k), "new": int(n)} for s, k, n in per],
            "zero": zero.group(1).strip() if zero else "", "dropped": dropped.group(1).strip() if dropped else "",
            "fetches_ok": int(fetches.group(1)) if fetches else None,
            "fetches_failed": int(fetches.group(2)) if fetches else None}


def settings_lines(market, apply=False, settings_path=None, news_only=False):
    import collect_news as cn
    collect_news_root = cn.ROOT
    cn.ROOT = ROOT
    try:
        cfg = cn.load_config(market)
    finally:
        cn.ROOT = collect_news_root
    domains = []
    for ds in cfg["source_domains"].values():
        domains += ds
    if not news_only:  # deck-only domains can be left to the interactive deck build
        domains += [x["domain"] for x in cfg.get("deck_sources") or []]
    wanted = []
    for dm in domains:
        dm = dm.lower().strip()
        bare = dm[4:] if dm.startswith("www.") else dm
        for v in (bare, "www." + bare):
            rule = f"WebFetch(domain:{v})"
            if rule not in wanted:
                wanted.append(rule)
    sp = Path(settings_path) if settings_path else ROOT / ".claude" / "settings.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    allow = st.setdefault("permissions", {}).setdefault("allow", [])
    new = [r for r in wanted if r not in allow]
    if apply and is_draft(market):
        raise SetupError("config.yaml is still a draft: settings lines are applied after Michael approves (finalize)")
    if apply and new:
        allow.extend(new)
        sp.write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
    return new


def existing_task_markets():
    """Markets that already have scheduled tasks (from Task Scheduler, folder \\MarketAgent\\)."""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-ScheduledTask -TaskPath '\\MarketAgent\\' -ErrorAction SilentlyContinue | "
                            "Select-Object -ExpandProperty TaskName"],
                           capture_output=True, text=True, timeout=60)
        lines = [n.strip() for n in r.stdout.splitlines() if n.strip()]
    except (OSError, subprocess.TimeoutExpired):
        lines = []
    return sorted({n.split()[0] for n in lines})  # "israeli-credit collector" -> israeli-credit


def task_commands(market, taken=None):
    if is_draft(market):
        raise SetupError(f"markets/{market}/config.yaml is a draft (setup_status: draft): no scheduled tasks "
                         f"until Michael approves it (finalize)")
    taken = sorted(set(existing_task_markets() if taken is None else taken) - {market})
    k = len(taken)
    times = {}
    for kind, (h, m) in TASK_BASE.items():
        t = datetime(2000, 1, 1, h, m) + timedelta(minutes=TASK_STEP[kind] * k)
        times[kind] = t.strftime("%H:%M")
    root = str(ROOT)
    ps = f'''$root = "{root}"
$s1 = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
$a1 = New-ScheduledTaskAction -Execute "C:\\Windows\\pyw.exe" -Argument "scripts\\collect_news.py --market {market}" -WorkingDirectory $root
$t1 = New-ScheduledTaskTrigger -Daily -At {times["collector"]}
Register-ScheduledTask -TaskPath "\\MarketAgent\\" -TaskName "{market} collector" -Action $a1 -Trigger $t1 -Settings $s1 -Description "Daily news collection (market agent)"
$s2 = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 32)
$a2 = New-ScheduledTaskAction -Execute "C:\\Windows\\pyw.exe" -Argument "scripts\\run_digest.py --market {market}" -WorkingDirectory $root
$t2 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At {times["digest"]}
Register-ScheduledTask -TaskPath "\\MarketAgent\\" -TaskName "{market} weekly digest" -Action $a2 -Trigger $t2 -Settings $s2 -Description "Weekly digest with failure alerts (market agent)"'''
    return {"markets_with_tasks": taken, "collector_time": times["collector"],
            "digest_time": f"Sunday {times['digest']}", "powershell": ps}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="/new-market helper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("start", "propose", "approve", "status", "test-feeds", "save", "summary", "settings", "tasks",
                 "draft", "check-round", "report", "finalize"):
        sp = sub.add_parser(name)
        sp.add_argument("--market", required=True)
        if name == "draft":
            sp.add_argument("--file", required=True, help="every list in one YAML file")
        if name == "check-round":
            sp.add_argument("--kind", required=True, choices=list(CHECK_ROUNDS))
            sp.add_argument("--findings", required=True, help="the checker's output, saved verbatim")
        if name == "start":
            sp.add_argument("--name", required=True, help='market name, e.g. "Renewable Energy Market"')
        if name in ("propose", "approve"):
            sp.add_argument("--list", required=True, choices=LISTS)
            sp.add_argument("--file", required=(name == "propose"))
        if name == "test-feeds":
            sp.add_argument("--file", required=True)
        if name == "settings":
            sp.add_argument("--apply", action="store_true")
            sp.add_argument("--news-only", action="store_true",
                            help="only the source_domains the weekly digest uses, not deck_sources")
    a = ap.parse_args()
    try:
        if a.cmd == "start":
            start(a.market, a.name)
            print(json.dumps(status(a.market), indent=1))
        elif a.cmd == "propose":
            propose(a.market, a.list, a.file)
            print(f"'{a.list}' proposed; show it to Michael and wait for approval")
        elif a.cmd == "approve":
            approve(a.market, a.list, a.file)
            print(json.dumps(status(a.market), indent=1))
        elif a.cmd == "status":
            print(json.dumps(status(a.market), indent=1))
        elif a.cmd == "test-feeds":
            for r in test_feeds(a.market, a.file):
                print(json.dumps(r, ensure_ascii=False))
        elif a.cmd == "save":
            print(f"Saved {save(a.market)}")
        elif a.cmd == "summary":
            print(json.dumps(summary(a.market), indent=1, ensure_ascii=False))
        elif a.cmd == "settings":
            new = settings_lines(a.market, apply=a.apply, news_only=a.news_only)
            print(("Added" if a.apply else "Lines to add (after approval, run with --apply)") + f": {len(new)}")
            for r in new:
                print(f'  "{r}",')
        elif a.cmd == "draft":
            print(f"Draft saved: {draft_all(a.market, a.file)} (setup_status: draft)")
        elif a.cmd == "check-round":
            r = check_round(a.market, a.kind, a.findings)
            print(f"{a.kind} round {r['round']} recorded ({r['file']}, sha256 {r['sha256'][:12]}): {r['summary']}")
        elif a.cmd == "report":
            print(setup_report(a.market), end="")
        elif a.cmd == "finalize":
            print(f"Final: {finalize(a.market)}")
        elif a.cmd == "tasks":
            t = task_commands(a.market)
            print(f"Markets with tasks: {', '.join(t['markets_with_tasks']) or 'none'}")
            print(f"Proposed: collector daily {t['collector_time']}, digest {t['digest_time']}\n")
            print(t["powershell"])
    except SetupError as exc:
        print(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
