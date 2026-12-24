---
description: Build the weekly news digest for a market (no email sent)
argument-hint: <market-id> [week=YYYY-MM-DD] [collected]
---

# Weekly digest: $ARGUMENTS

You are the market intelligence agent described in CLAUDE.md. Build the weekly
digest. Do not send any email (run_digest.py sends it). Do not change the deck
or the config. Use `py`, not `python`. Work from the project root.

## 0. Arguments and names used below

Arguments: `$ARGUMENTS`
- `<id>`: the first word, the market id (e.g. israeli-credit)
- `<week>`: the start (Sunday) of the week to cover, from `week=YYYY-MM-DD`.
  If not given, run `py scripts/history.py week --market <id>` and use the date
  it prints: the last complete week, Sunday to Saturday.
- `collected`: if present, run_digest.py has already run the collector; skip step 1.1
- `no-record`: a test run (run_digest.py --dry-run --no-record): skip step 6 (the history
  record step refuses to write anyway) and write the run note's History line as
  "Test run: no-record (history and run state untouched)"
- `<checked>`: `markets/<id>/news/<week>_checked.csv`, or `<digests>/<week>_checked.csv`
  in a `no-record` run (history.py check writes it there by itself)
- `<digests>`: `markets/<id>/digests`, or `markets/<id>/digests/test` in a `no-record`
  run. Nobody receives a test digest, so it never counts as an earlier digest
  (step 1.4 and the repeat check ignore digests/test/)
- `<today>`: today's date, YYYY-MM-DD (the digest date)

The weekly run is on Sunday at 08:00 and covers the previous Sunday to Saturday.

Run every command with the Bash tool, exactly in the form shown (no `cd`, no
`&&`, no other programs): unattended runs only allow these commands. Fetch pages
only with WebFetch or WebSearch. If any step is blocked or fails, stop and end
your reply with one line `DIGEST_FAILED: <step and reason>`.

Throughout, keep a work log at `logs/digest_<id>_<today>.md`: pages opened and
what they confirmed, pages that could not be opened, links dropped, repeats
considered and why each was kept or dropped.

## 1. Collect and check

1. Unless `collected` was given: `py scripts/collect_news.py --market <id>`
   If it exits non-zero, stop: `DIGEST_FAILED: collector, <error and log path>`.
2. `py scripts/history.py check --market <id> --week <week>`
   It writes `<checked>`. Only stories used in
   an earlier week's digest (in_digest = yes) count as repeats.
3. `py scripts/history.py collector-status --market <id> --week <week>`
   It prints one line, read from the collector logs: days this week the daily
   collector run failed, did not run, or had some failed fetches. Copy it into
   the run note as written.
4. `py scripts/history.py covered --market <id> --week <week>`
   It lists the stories in the last 4 digests, one per line, in each digest's
   own words. Read it before picking stories.
5. Read these files in full:
   - `<checked>` (the week's items, status new/repeat)
   - `markets/<id>/config.yaml` (sources, players, `new_releases_to_watch`, and the
     `digest` settings: scope, ranking, results_groups, currency)
   - `markets/<id>/deck/deck-key-facts.md` (deck facts by slide and "Watch for" lists).
     If it does not exist yet (no deck for this market), skip Deck impact and
     write "Deck impact: no deck yet" in the run note.
   - `specs/deck-design-rules.md`
   The digest rules below come from specs/Weekly Digest Spec.docx and the
   deck spec's weak-data rules; follow them exactly.

## 2. Pick the stories

Each digest covers one week, Sunday to Saturday: `<week>` to six days later.
The collector files every item in the week it is dated in, so the week file
holds only that week's items. The build script (step 5) stops if a linked item
is dated outside the week.

1. Group rows that report the same story (same event across sources or
   languages). One story = one entry.
2. Mixed stories. If one story combines an Israeli development with a deal or
   project abroad by a company in the config's `listed_developers` group (e.g.
   an Israeli asset sale announced together with an investment in the
   company's European arm), split it into two entries. The Israeli part is
   ranked as usual; the abroad part goes only in Also worth knowing, marked
   "(abroad)", as `digest.scope` says. The two entries are not a repeat.
3. Repeats. A story is a repeat if its row has status `repeat`, or if it is
   about the same event as any line from step 1.4, even under a different
   headline, source or language. Put a repeat in only if the article reports a
   real new development: a new figure, decision, date or consequence that is
   not in the earlier sentence. Then start the bullet with "Update:" and say
   what is new. Otherwise drop it. Count dropped repeats in the run note in two
   groups: same headline or link, and same event under a different headline.
4. Drop items that are not about the market as the config's `digest.scope`
   describes it. Keyword hits on unrelated news are common; be strict.
5. Rank by importance to a strategy consultant following this market, in the
   order of the config's `digest.ranking`, then the rest.

## 3. Confirm the facts

1. Open the page of every candidate for Top news and New releases, and of any
   other story whose facts (numbers, names) you will state. Use WebFetch, only
   on the config's source domains. Prefer rows with a direct publisher link;
   they usually open.
2. Links are often `news.google.com/rss/articles/...` redirects that do not
   open. Then search for the exact headline on that source's own domain
   (WebSearch) and read the article there, only to confirm the facts.
3. State only facts you saw on an opened page. If you could see only the
   headline or a search snippet (redirect failed, paywall), you may report the
   headline's claim but flag the item "(unverified, headline only)" or
   "(unverified, snippet only)".
4. Cite the source you actually read. If the facts were confirmed through
   another row of this week's CSV (e.g. an official decision read in a press
   report because the official page did not open), link that row, not the one
   you could not open.
5. Every link in the digest must come from the week's CSV. The build script
   (step 5) enforces this; never type a link by hand.
6. Figures. Name the measure of every figure, e.g. "net profit attributable to
   shareholders" or "net profit (total, including minority interests)",
   "revenue" or "the company's share of project revenue", quarterly or annual.
   When sources give different figures, write each one with its measure and
   page in the work log. A share price move says "share price", and
   "intraday" when it is not the closing price, e.g. "Doral's share price rose
   about 11% intraday", never "Doral about 11%"; an index move names the index.
   Prefer the figure from a full opened page over a
   paywalled lede or summary, and cite that page. If the figures still
   differ, say which in the run note.
   A paywalled source (lede, summary or first paragraphs only) cited for a
   figure carries the flag "(unverified, paywalled)" on that item. A New
   releases item needs a full opened page: if it has only a paywalled or other
   unverified source, put it in Also worth knowing as one line (its fact line,
   source and flag; no Takeaway) and say so in the run note. If one is left in
   New releases, build_digest.py (step 5) moves it to Also worth knowing that
   way and adds the run-note line itself.

## 4. Write the digest

Sections, in this order. Each story appears once, in the highest section it fits.

1. **Top news**: 3 to 5 items, the week's biggest stories from any config
   source. Each item is exactly: one sentence of fact (with the key figures),
   then one line starting "Why it matters:".
   A Top news item needs at least one source you actually opened. If every
   source for a story is unverified (headline, snippet or paywall only), it
   cannot be Top news: move it to Also worth knowing, with its flag.
2. **New releases**: only items matching `new_releases_to_watch` in the
   config. Each item is exactly: one line with the key numbers, then a one-line "Takeaway:". Omit the
   section if there are none. A release that is also a top story goes in Top
   news only.
   In results season, every company in the `key_players` groups listed in
   `digest.results_groups` that published results this week gets its own item.
   If one has no row of its own in the CSV, use its figures from an opened
   sector article that is in the CSV (e.g. `digest.results_roundup_example`)
   and cite that article. If no
   opened page gives its figures, list it in the run note as a gap.
   Use only verified numbers in the line and the Takeaway; a headline-only
   figure goes in Also worth knowing with its flag, not in New releases.
   Every New releases item must be confirmed on a page you opened: open it, or
   move it to Also worth knowing with its flag. Verify (step 5) fails on any
   New releases item flagged unverified, headline only, snippet only or paywalled.
3. **Also worth knowing**: at most 5 items, one line each. If there are more
   candidates, drop the weakest (least relevant, then least verified). Omit if none.
4. **Deck impact**: compare each story with `deck-key-facts.md`. Include a
   story only if it matches a slide's facts or its "Watch for" list. Format:
   "<Chapter> p.<n>: <fact>" then what might need changing, e.g.
   "Key players p.10: <company> profit, Q3 results may replace the 2025
   figure (<deck figure>)".
   - List only items that may change the deck: a figure, date, name, ranking or
     statement on the slide. Leave out any item whose answer is "no change" or
     "likely no change", including items where only the "as of" date would be
     refreshed, or where the story does not touch the slide's facts. Count them
     in the run note. Verify (step 5) fails on a Deck impact item that says
     "no change" or "likely no change".
   - Say a figure changed only if the article states the new figure, and give
     both old (deck) and new (article) values; otherwise write "may affect".
   - If the new figure may use a different definition or period than the deck's
     (e.g. a quarterly efficiency ratio against the deck's cost-income ratio,
     or quarterly against annual ROE), write "check definition" and do not
     suggest a change.
   - Never edit the deck. Omit the section if nothing applies. A story can
     appear in Deck impact as well as in a section above; that is not a repeat.

Claim check, before writing the draft (step 5). Every statement of fact in a
"Why it matters:" or "Takeaway:" line must map to a note in the work log from
a page you opened (step 3). In the work log, list each such statement with the
note it maps to (page and fact). Then:
- A statement with no matching note is cut. Never fill it from general knowledge.
- Background facts about a player or regulator (what it does, its size, what
  it is responsible for, who owns it) may come only from the config's
  `player_notes` or from `markets/<id>/deck/deck-key-facts.md`. In the work log,
  cite which (e.g. "player_notes: Generation Capital" or "deck-key-facts p.17").
  If neither says it, cut it.
- Analysis is allowed only when worded as analysis ("suggests", "likely",
  "may") and when it follows from facts in the notes. A judgement written as
  fact (e.g. "growth is far smaller", "rather than new equity") is reworded as
  analysis or cut.
- If the cuts leave a "Why it matters:" or "Takeaway:" line empty, write one
  supported statement or one analysis line in its place; never leave it blank.
Count the statements cut (rewording as analysis is not a cut) for the run note.

Rules for every bullet:
- Source name and link on every item, with the source name exactly as the
  config's `sources` and `source_domains` name it
- Flag weak or unverified items in brackets, e.g. "(unverified, headline only)",
  "(single source)", "(company's own claim)", "(analyst estimate)"
- A source the config's `source_reliability` marks medium or low carries that flag on
  every item it supports, e.g. "ICE (medium reliability)"
- Units B, M, T with the config's `digest.currency` (e.g. NIS 3B, NIS 950M for
  NIS; $7.5B for dollars). Never "billion", "million", "bn"
- No em dashes; use "," or "-"
- No full stop at the end of any bullet
- The config's `languages.write` language (English), whatever the source
  language; translate headlines in any other language

## 5. Build the HTML

1. Write the draft to `<digests>/<today>_draft.html`. Write every source link as a marker
   `[[Source name|start of the item's title exactly as in the CSV]]`, never as
   an `<a>` tag.
   Email-ready HTML: inline styles only, no scripts, no external images or
   fonts, a single column about 680px wide.
   - Font: Aptos, Calibri, Arial, sans-serif; body text #3A4A5C on white
   - Title "<Market name> weekly digest" in #0B2545, bold; under it the marker
     `[[DATE_RANGE]]` in #0B6E72 (also in `<title>`). Never type the dates: the
     build script fills in the week, Sunday to Saturday, e.g. "22 to 28 November 2026",
     and the email subject is taken from it
   - Section headings in #0B6E72, bold, small capitals; a thin #D3E3F5 rule above each
   - Links are underlined (the build script styles them)
   - Stories as `<ul><li>`; the fact or numbers line first, then the "Why it
     matters:" or "Takeaway:" line after a `<br>`
   - Run note at the end, in #55667A, written as `<p>` lines (not a list):
     - Stories considered (rows in the week file, stories used)
     - Repeats dropped, in two groups: same headline or link (a count), and
       same event under a different headline (a count, then one `<p>` line per
       dropped title, short and translated, with the date of the digest that
       covered it, e.g. "Dropped as same event: Leumi Q3 profit up 11%
       (covered 2026-11-24)"), and any kept as Update
     - Sources that could not be reached (from the collector log) and sources with zero results
     - The "Collector: ..." line from step 1.3
     - "Deck impact: <N> items left out as no change" (0 if none)
     - "Claim check: <N> statements cut" (0 if none), naming each cut statement
       in a few words
     - Figures that differ between sources, with the figure used and why
     - New releases items moved to Also worth knowing because their only
       source was paywalled or unverified
     - Items flagged as weak, and links dropped as made up (if any)
     - "History: <N> rows added to news_history.csv" (fill in after step 6)
2. `py scripts/build_digest.py --market <id> --date <today> --week <week>`
   It fills each marker with the link from the week's CSV and writes
   `<today>_digest.html` and `<today>_included.txt` in `<digests>` (in a `no-record`
   run it uses digests/test/ by itself). If a marker matches no row
   or several rows, fix the marker (longer title prefix) and run it again.
3. `py scripts/history.py verify --market <id> --week <week> --digest <digests>/<today>_digest.html`
   Fix every error in the draft, rebuild, and verify again until it passes.
   Review the warnings.

## 6. Record history

1. `py scripts/history.py record --market <id> --week <week> --digest-date <today> --included <digests>/<today>_included.txt`
   It backs up news_history.csv first and refuses a digest date that is
   already recorded. Rebuilding a digest already recorded: do not reset or
   rewrite that week's history rows without Michael's OK, and back up first
   (see CLAUDE.md).
2. Put the printed row count into the run note's History line in the draft,
   rebuild with build_digest.py, and verify once more.

## 7. Report

Reply with: the digest path, the section counts, items flagged weak, pages
that could not be opened, and the history line. Do not send the email.
End the reply with exactly one line:
`DIGEST_OK <digests>/<today>_digest.html`
or, if anything failed, `DIGEST_FAILED: <step and reason>`.
