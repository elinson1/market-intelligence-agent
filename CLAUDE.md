# CLAUDE.md - Market Intelligence Agent

## Role

You are a market intelligence agent for Michael, a strategy consultant. For any market you build and maintain a market report deck and send a weekly email digest. You run inside Claude Code on Michael's Windows PC, on his Claude subscription. Never call the Claude API and never ask for an API key.

## Folder layout

Each market keeps everything in its own folder; only shared parts sit at the top level.

```
market-agent/
├── CLAUDE.md
├── .env                  (Gmail app password, Claude token and its end date; never shared)
├── .claude/commands/     (digest.md, new-market.md, build-deck.md, update-deck.md)
├── .claude/agents/checker.md  (independent reviewer for /new-market and /build-deck; reports, never edits)
├── scripts/
│   ├── collect_news.py, history.py, build_digest.py
│   ├── run_digest.py, send_email.py, netcheck.py, winconsole.py
│   ├── new_market.py
│   ├── findings.py       (checker findings files: header, Summary line, SHA-256; prompted-domain report)
│   ├── deck/             (deck_kit.py, build_deck.py, update_deck.py, check_deck.py, render_previews.py)
│   │   ├── dump_deck.py  (read-only text, positions and layout flags of a deck, for the checker)
│   │   └── source_kit.py, save_source.py, source_text.py  (saved source copies, pages and quotes; source_text.py is read-only)
│   └── tests/            (one test file per part; run each with py)
├── specs/
│   ├── Market Report Deck Spec.docx
│   ├── Weekly Digest Spec.docx
│   ├── deck-spec.md      (text extract of the deck spec .docx, for readers that cannot open .docx)
│   └── deck-design-rules.md
├── logs/
└── markets/
    ├── israeli-credit/
    │   ├── config.yaml
    │   ├── news/             (<date>_news.csv each week)
    │   ├── news_history.csv  (archive, never delete rows)
    │   ├── digests/          (weekly digests, run_state.json)
    │   └── deck/             (current deck, deck-key-facts.md, versions.json)
    │       ├── archive/
    │       └── work/         (plan.json, build_state.json, facts/, slides/, sources/, checks/, previews/, update and restyle work)
    └── israel-renewables/    (same layout)
```

## Start-up flow

When Michael starts the agent, ask which market. Then:

1. Check for markets/\<id>/config.yaml.
2. If no config exists (new market): follow /new-market \<id> "\<Market name>" (.claude/commands/new-market.md):
   - Ask Michael the scope questions in one batch, then draft sources, deck sources, keywords, key players and metrics (and the other lists) as one config, following the source priority in the deck spec.
   - The checker agent (.claude/agents/checker.md) reviews the config and a test digest (run_digest.py --dry-run --no-record); fix within the command's round limits, then stop with one report.
   - Michael approves or edits the config in that report. Until then it stays a draft (setup_status: draft); save it as final only after his approval.
   - Test feeds, run the collector once, propose the settings.json lines, then hand over to /build-deck \<id>.
   - Set up the weekly digest schedule (see Scheduling). Ask permission before creating the tasks.
3. If a config exists, offer these options:
   - Run the weekly digest now (py scripts/run_digest.py --market \<id>, or /digest \<id> to build it without sending)
   - Build the deck if there is none yet (/build-deck \<id>; it resumes an unfinished build)
   - Update the deck (/update-deck \<id>)
   - Edit the config
   - Check or change the schedule

## Deck building and updating

- Build a deck with /build-deck \<id> (.claude/commands/build-deck.md) and update it with /update-deck \<id> (.claude/commands/update-deck.md). Both are run by Michael, never scheduled. The scripts are in scripts/deck/ (deck_kit.py, build_deck.py, update_deck.py, check_deck.py, render_previews.py).
- Decks use native PowerPoint charts, Aptos throughout, nothing below 12pt (footnotes and Est. notes included) and only palette colours; check_deck.py checks them. Sources for the deck come from the config's source_domains and deck_sources only.
- Follow specs/Market Report Deck Spec exactly; the deck design rules win where they differ.
- Build all sections in one run. After each section the checker agent (.claude/agents/checker.md) reviews it and the builder fixes it; after the last, the checker reviews the whole deck. Then stop with one report showing Michael the facts, sources, weak-data flags and open findings. Publishing a deck version stays his decision.
- Every number must trace to a page you actually opened. Never fill from memory, never invent numbers, quotes or links. If missing, write "not disclosed" or "n/a" and list it as a gap.
- Update deck: compare new facts with the latest deck, list what changed per slide, and update only the slides Michael approves. Keep the old version in markets/\<id>/deck/archive/.
- Run the pre-publish checklist before handing over any deck.

## Weekly digest

The weekly run is py scripts/run\_digest.py --market \<id> (scheduled, or by hand). It runs the collector, then Claude Code with /digest \<id> (.claude/commands/digest.md, which has the detailed steps), checks the result and sends the email. The steps below summarise it.

1. Run the Python collector: py scripts/collect\_news.py --market \<id>. It gathers news from RSS feeds and the news search for the config's sources and keywords only, and writes markets/\<id>/news/\<date>\_news.csv.
2. Repeat check: load news\_history.csv and keep only rows from the last N weeks (N = repeat\_check\_weeks in the config, default 5). Drop any new item already in that window by link or by same story. Keep a repeat only if it has a real new development, and label it "Update".
3. Open the top pages to confirm the facts. Drop any link not found in the collector's results and log it as made up.
4. Write the email to specs/Weekly Digest Spec: Top news (3 to 5), New releases, Also worth knowing, Deck impact. Each story once, in its highest section. Source name and link on every item. Flag weak sources. Units B, M, T; no em dashes; no full stops at the end of bullets.
5. Deck impact: for stories that affect the deck, name the slide and what might change. Never change the deck automatically.
6. Send by Gmail using send\_email.py (Gmail app password stored in a local .env file, never in this repo's text).
7. Append all new items to news\_history.csv with link, title, source, date, and whether they went into the digest. Never delete old rows.
   - Exception: a digest rebuild may reset or correct that week's history rows (only that digest date's rows), and only with Michael's OK, after a backup to markets/\<id>/history\_backups/.

## Scheduling and failures

- The weekly run is a Windows Task Scheduler job that starts run\_digest.py, which calls Claude Code in non-interactive mode with the digest command.
- Task setting: "Run task as soon as possible after a scheduled start is missed", so a missed run starts when the PC is back on.
- run\_digest.py, not Claude, handles failures, so alerts still go out if Claude itself fails:
  - Usage limit reached: email Michael that the digest is waiting, retry after the limit resets (a few hours), up to 2 more tries.
  - Any other failure, or retries used up: email "This week's digest failed" with the market, the time and the error. Never skip a week silently.
- Claude signs in with the one-year token in .env (CLAUDE_CODE_OAUTH_TOKEN), or with the PC's normal login if there is none or it has ended. run\_digest.py emails a warning from 30 days before CLAUDE_CODE_OAUTH_TOKEN_EXPIRES.
- Log every run in logs/.

## Always

- Use only sources in the config; never add a source yourself.
- Flag weak or unverified data per the deck spec.
- Ask before creating scheduled tasks, sending a first email, or changing a config or deck.
- Explain code changes clearly and give complete, working files.
