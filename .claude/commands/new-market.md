---
description: Set up a new market in one run (scope questions, full draft config, checker review, test digest), then ONE report for Michael's approval; schedule and hand over to /build-deck after it
argument-hint: <market-id> "<Market name>"
---

# New market: $ARGUMENTS

You are the market intelligence agent described in CLAUDE.md (the builder). Michael runs
this command himself; it is never scheduled. Set up the market `<id>` (the first word of
the arguments; the rest is the market name, e.g. "Renewable Energy Market"). Use `py`;
work from the project root.

How this run works: you ask Michael the scope questions once, then draft the whole
config, have the **checker** agent (`.claude/agents/checker.md`) review it, run a test
digest that touches no real state, have the checker review that, and stop with **one
report**. Nothing is final, no settings line is applied and no task is created until
Michael approves that report. Never add a source Michael has not approved (his scope
answers and the report approval are where he approves them).

## Commands only Michael starts

Never run these unless Michael's own message in this session tells you to run that exact
step: `build_deck.py publish`, `build_deck.py migrate --write`, `new_market.py finalize`,
`new_market.py settings --apply`, and any command with `--accept-open` or
`--accept-unresolved`. `.claude/settings.json` lists them under `ask`, so each one stops for
his OK even in an approved run; never try to get around that (another spelling, PowerShell,
a script that calls them). Run commands with the Bash tool, in the form shown here.

Files (all in `markets/<id>/setup/`):
- `scope.yaml`: Michael's scope answers, as he gave them
- `config_draft.yaml`: every list in one file (keys: the list names in step 2)
- `checks/config.r<N>.md`, `checks/digest.r<N>.md`: the checker's output, verbatim
- `assumptions.md`: each "for Michael to decide" point you settled mid-run, and how
- `log.md`: pages you opened (with URLs), feed tests, test runs, fixes made per round.
  The checker never reads log.md or assumptions.md.

## 1. Start and scope questions (the only stop before the report)

1. `py scripts/new_market.py start --market <id> --name "<Market name>"`
   It stops if `markets/<id>/config.yaml` exists and is final (the market is set up: offer
   CLAUDE.md's options instead). If a draft exists, it resumes: read `scope.yaml`, the
   latest `checks/` files and `log.md`, and continue at the first step not done.
2. Ask Michael **all** scope questions in one message, with your suggested answer for each:
   - region: which country or region the market covers
   - projects or activity abroad by local companies: in or out of market size
   - sectors or segments in scope, and any that are out
   - players he already knows should count (or should not), and any known name clashes
   - anything else that would change the config (audience, currency)
   Write his answers to `scope.yaml` exactly as given. From here on, run unattended.

## 2. Draft the whole config

Research and write every list into `config_draft.yaml`, following the deck spec's source
priority (`specs/deck-spec.md`) and the scope answers. Log every page you open in `log.md`.

1. **sources**: groups in the spec's source priority: official bodies (central bank,
   statistics office, regulators, ministries), company filings, international bodies,
   industry and financial press (per language), law firms and rating agencies.
   Name each source; only established, reachable sources whose domain you opened.
2. **deck_sources**: sources the deck needs beyond the news sources, each with its web
   domain and use: international bodies (e.g. IEA, IRENA, OECD), company investor-relations
   sites, statistics portals. `[{name, domain, use}]`. Every page the deck uses must come
   from `source_domains` or `deck_sources`.
3. **keywords**: themes with `he:` and/or `en:` lists. Short, specific phrases, with
   spelling variants; no bare generic or ambiguous words.
4. **key_players**: groups of players (the groups also drive `digest.results_groups`),
   with `_notes:` (they become `player_notes`) for every name that could be confused,
   parents vs subsidiaries, and players with activity abroad.
5. **key_players_he** (only if the keywords have Hebrew lists): Hebrew names, `search` for
   players worth a query, `match` terms; safer forms for generic names.
6. **metrics**: what the deck measures, as the official sources publish it, including
   `comparison`: the deck's country comparison metric.
7. **new_releases_to_watch**: official data and results the digest's New releases covers.
8. **digest**: `scope` (one line, matching `scope.yaml`), `ranking`, `results_groups`,
   `results_roundup_example` (optional), `currency`.
9. **region**: `market_region`, `company_origin`, `languages: {search: [...], write: English}`,
   `google_news_editions` (only if not the defaults: Hebrew = Israel, English = US),
   `en_query_suffix` (e.g. "Israel", or "" for a global market), `week_start: sunday`.
10. **exclude_phrases**: phrases whose words must not count as keyword hits.
11. **feeds**: find each news source's RSS feeds and test them: write candidates to
    `feeds_test.yaml` (`- {source, name, url}`) and run
    `py scripts/new_market.py test-feeds --market <id> --file markets/<id>/setup/feeds_test.yaml`
    (it needs the keywords in the draft: run step 12 first without `feeds`; it keeps the
    lists and writes config.yaml once every list is in). Then
    `feeds`: `source_domains` for every news source, `rss_feeds` with
    `keep: keyword|all|keyword_region`, optional `google_news_site_queries`.
12. `py scripts/new_market.py draft --market <id> --file markets/<id>/setup/config_draft.yaml`
    validates every list and writes `config.yaml` with `setup_status: draft`. While it is a
    draft, run_digest.py runs only with `--dry-run`, and `tasks` and `settings --apply` refuse.
    Every later change goes into `config_draft.yaml` and through `draft` again, never into
    config.yaml by hand.

## 3. Checker review of the config (up to 3 rounds)

For round N = 1, 2, 3:

1. Call the checker (Agent tool, `subagent_type: checker`) with only the task line and paths,
   no summary of your work, no reasons, no hints:
   `mode=config market=<id> round=<N> files=markets/<id>/config.yaml, markets/<id>/setup/scope.yaml, markets/<id>/setup/feeds_test.yaml, .claude/settings.json previous=<checks/config.r1.md ... r(N-1)>`
   and the settings lines from `py scripts/new_market.py settings --market <id> --news-only`.
2. Save its reply **verbatim** (Write tool, the exact text, nothing added or trimmed) as
   `markets/<id>/setup/checks/config.r<N>.md`, then
   `py scripts/new_market.py check-round --market <id> --kind config --findings markets/<id>/setup/checks/config.r<N>.md`
3. Fix every must fix and should fix in `config_draft.yaml` and run `draft` again. For a
   **for Michael to decide** finding: take the narrower reading (e.g. projects abroad out,
   the disputed player out, the weaker source not used for key numbers), write the point and
   your choice to `assumptions.md`, and continue. Log the fixes in `log.md`.
4. Stop the rounds when a round has 0 must fix, or after round 3.

## 4. Test digest and its review (up to 3 test runs)

For run N = 1, 2, 3:

1. `py scripts/run_digest.py --market <id> --dry-run --no-record` (run it in the background
   and wait for it to finish; it can take longer than 10 minutes). It runs the collector,
   then `/digest` in a separate Claude run, and saves the digest in
   `markets/<id>/digests/test/` and the email as a .eml in `logs/`. No email is sent;
   news_history.csv and run_state.json are not touched. It uses only the current allow list:
   pages on domains not in it are blocked in that run, and the log lists them.
2. Call the checker: `mode=test-digest market=<id> round=<N> files=markets/<id>/digests/test/<today>_digest.html, markets/<id>/digests/test/<today>_included.txt, markets/<id>/news/<today>_news.csv, markets/<id>/config.yaml, <the .eml in logs/> previous=<checks/digest.r1.md ...>`
3. Save its reply verbatim as `checks/digest.r<N>.md`, then
   `py scripts/new_market.py check-round --market <id> --kind digest --findings markets/<id>/setup/checks/digest.r<N>.md`
4. Fix the config (keywords, exclude phrases, player notes, feeds) through `draft`, with the
   same rule for "for Michael to decide" points. Run again only if a round had must-fix
   findings or the noise needs another config change; stop after run 3.

## 5. ONE report to Michael, then stop

Run `py scripts/new_market.py report --market <id>` and write the report from it:

1. **Final config**: the lists in short tables (sources by priority, deck sources, keyword
   themes with examples, players by group with notes, metrics, digest scope).
2. **Sample digest**: the path of the last test digest and .eml, and its Top news titles.
3. **What was fixed**, by round, and the checker's own Summary line for every round, quoted
   from the report output.
4. **Open findings**: every finding not fixed, with its severity.
5. **Decisions for Michael**, only these: scope, which players count, source reliability.
   Include each assumption from `assumptions.md` with the narrower reading you took.
6. **settings.json lines** the weekly digest needs, and the **domains that asked for
   permission** during the run, as proposed allow lines for him to decide on.
7. Anything blocked by the allow list in the test runs (from the run logs).

**Stop.** Nothing is saved as final and no schedule is created until Michael approves.
If he asks for changes, make them through `draft`, rerun the checker or the test digest as
needed, and report again.

## 6. After Michael approves

Each step below runs only when Michael's message tells you to, and finalize and
settings --apply stop for his OK as well.

1. `py scripts/new_market.py finalize --market <id>`: config.yaml loses `setup_status`.
2. The settings.json lines he approved: `py scripts/new_market.py settings --market <id> --news-only --apply`
   (only the lines he approved; edit the file instead if he approved a subset). Then rerun
   the trust check (a non-interactive `claude -p` run of an allowed command, as run_digest.py does):
   `py -c "import sys; sys.path.insert(0, 'scripts'); import run_digest as r; from argparse import Namespace; from pathlib import Path; r.setup_logging('<id>'); r.Run(Namespace(market='<id>', dry_run=True, week=None, simulate=None, retry_wait_seconds=None), Path('logs/trust_check.log')).trust_check(); print('trust check passed')"`
3. Scheduled tasks: `py scripts/new_market.py tasks --market <id>` prints the two tasks
   (collector daily, digest on Sunday), staggered after the markets that already have tasks,
   so two Claude runs never overlap (the shared lock waits anyway). Show the times and the
   commands, **stop**, and create them only after Michael's OK (PowerShell). Confirm with
   `Get-ScheduledTask -TaskPath "\MarketAgent\"`. Then set `collector_task_since: <YYYY-MM-DD>`
   in `markets/<id>/config.yaml`, after `week_start`, and show Michael the line first. The
   digest task starts without `--dry-run` only after Michael says the first emails look right.
4. Tell Michael the market is set up and that the deck is next: `/build-deck <id>`.

## Checklist

One column per market set up with this command. Tick a step only when it is done and
checked (for tasks: `Get-ScheduledTask -TaskPath "\MarketAgent\"`).

| Step | israel-renewables (old list-by-list flow) |
|---|---|
| 1 Scope answers | n/a |
| 2-4 Draft, checker rounds, test digests | n/a (lists approved one at a time) |
| 5 Report approved | [x] |
| 6.1 Finalized | [x] (saved after approval) |
| 6.2 Permissions applied, trust check passed | [x] |
| 6.3a Collector task (daily 21:15), `collector_task_since` set | [x] 1 Dec 2026 |
| 6.3b Digest task (Sunday 09:30, live, pyw.exe) | [x] 7 Dec 2026; first run 13 Dec 2026 (week 6 to 12 Dec) |
| 6.4 Hand over: deck built | [x] v1, 3 Dec 2026 |
