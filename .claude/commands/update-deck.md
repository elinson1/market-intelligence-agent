---
description: Make the next version of a market's deck from the digests' Deck impact items (interactive, with approvals)
argument-hint: <market-id>
---

# Update the deck: $ARGUMENTS

You are the market intelligence agent described in CLAUDE.md. Michael runs this
command himself; it is never scheduled. Make version N+1 of the deck of market
`$ARGUMENTS` with only the slide changes Michael approves. Follow CLAUDE.md,
specs/Market Report Deck Spec.docx and specs/deck-design-rules.md (the design rules win
where they differ; minimum text size is 12pt everywhere, footnotes included).
Use `py`. Work from the project root. Ask before anything you are not sure is allowed.

Keep a work log at `markets/<id>/deck/work/update_v<N+1>/log.md`: pages opened and what
they confirmed, pages that could not be opened, decisions and approvals.

## Commands only Michael starts

Never run these unless Michael's own message in this session tells you to run that exact
step: `update_deck.py publish`, `update_deck.py restyle-publish`, and any command with
`--accept-open` or `--accept-changed`. `.claude/settings.json` lists them under `ask`, so each one stops for his
OK even in an approved run; never try to get around that. Run commands with the Bash tool,
in the form shown here.

## 1. Where the deck stands

0. If `update_deck.py` stops with "a /build-deck build is not finished", tell Michael and
   stop: the build has to finish first. If it warns that the deck is still a draft, tell
   Michael before going on.
1. `py scripts/deck/update_deck.py status --market <id>`: current version vN, its date,
   data cut-off.
2. `py scripts/deck/update_deck.py impact --market <id>`: the Deck impact items of every
   digest after vN's date, by slide. It writes `work/update_v<N+1>/impact.json`.
   If the folder already has `proposals.md`, an update is in progress: read the log and
   continue where it stopped.
3. Read `markets/<id>/deck/deck-key-facts.md`, the market config (sources and
   `deck_sources`), and the affected slides:
   `py scripts/deck/update_deck.py show --market <id> --slides <n,n,...>`

## 2. Check every item against sources

For each Deck impact item, in slide order:
1. Open the item's source (the digest link). Google News links do not open: search the
   headline on the source's own domain and read the article there.
2. Where the deck figure comes from an official body or a company filing (see the slide's
   speaker notes), look for the new figure there too: the spec's source priority is
   official bodies, then company filings, then international bodies, then press.
   Use only sources in the config (`sources`, `source_domains`, `deck_sources`).
3. Decide, and record it in `work/update_v<N+1>/facts.json` (one entry per fact: claim,
   value, unit, source, url, opened date, tier, reliability, weak-data flags):
   - **change**: an opened source states the new figure or fact for the slide's definition
     and period. Give old (deck) and new value.
   - **check definition**: the new figure may use a different definition or period (e.g.
     quarterly against annual): no change; note what would be needed.
   - **no change**: the item does not change what the slide says.
   - **not confirmed**: no opened source states it; no change, list it as a watch item.
4. Never fill a figure from memory; never invent a number, quote or source. Flag weak data
   (single source, headline only, company's own claim, older than 12 months).
5. Save every source you rely on in `deck/work/sources/` (`save_source.py`, as in
   /build-deck) and give each fact `source_file`, `page` and the exact `quote`.

## 3. Propose, slide by slide (stop for approval)

Write `work/update_v<N+1>/proposals.md` and show it to Michael. For each slide with at
least one item:
- the item(s) and the decision (change / check definition / no change / not confirmed)
- for each change: the exact current text and the proposed text, the source and date,
  reliability; the sources-line and speaker-notes changes that go with it
- for an action title or So what change: one insight sentence, 2 lines at most; no full
  stop at the end of So what text
Also list the deck-wide changes: switch all fonts to Aptos; the data cut-off in the
executive summary's sources line and the appendix if facts after the old cut-off are used.

**Stop.** Michael approves, edits or rejects each slide. Change only approved slides.

## 4. Build the candidate

Two ways; the proposals say which:
- **Text edits** (most digest updates): steps 1-2 below.
- **Regenerated from the build** (`--from-build`, for a deck made by /build-deck when the
  approved changes go beyond text: charts, the appendix, many slides): steps 3-4.

1. Write `work/update_v<N+1>/changes.json` with only the approved edits (format in
   `scripts/deck/update_deck.py`). Each `replace` must match exactly one run; use
   `replace_shape` for a whole text box. Every changed claim gets a speaker-notes line
   with its source link (`notes_append`).
2. `py scripts/deck/update_deck.py build --market <id> --changes markets/<id>/deck/work/update_v<N+1>/changes.json`
   It writes `candidate.pptx`, runs the pre-publish checks (`check.txt`) and renders the
   changed slides to `previews/`.
3. `py scripts/deck/update_deck.py from-build --market <id>` copies the build's JSON to
   `update_v<N+1>/base/` (never edited) and `update_v<N+1>/build/`. Make only the approved
   changes, in `build/` (facts, slides, storyline, plan: e.g. an approved deviation goes in
   `plan.json` under `deviations` with date, slide, what and "Michael's decision"), then
   `py scripts/deck/update_deck.py build --market <id> --from-build`: the whole deck is
   regenerated (numbers traced to facts, saved copies and quotes checked, appendix rebuilt)
   and every slide is previewed.
4. **Text diff**: write `update_v<N+1>/change_map.json`
   (`[{"tracker": "<section tracker, or its start>", "contains": "<text in the line, or *>",
   "finding": "<number>"}]`), then `py scripts/deck/update_deck.py text-diff --market <id>`.
   It lists every slide-text change against vN in `text_diff.md`; each line not tied to an
   approved finding is marked UNTIED and needs Michael's approval (report them all).
5. Look at every preview yourself: no overflow, no overlap, text fits its box. Fix errors
   caused by the changes. Errors that were already in vN (list them) are reported, not
   fixed, unless Michael approves a fix.
6. **Checker round.** Call the checker (Agent tool, `subagent_type: checker`) with only the
   task line and paths:
   `mode=deck market=<id> round=<N> slides=<changed slides>,2 files=markets/<id>/deck/work/update_v<N+1>/candidate.pptx, markets/<id>/deck/work/update_v<N+1>/facts.json (or build/facts/), markets/<id>/deck/work/update_v<N+1>/previews/ previous=<earlier rounds>`
   For a `--from-build` update every slide is regenerated: use `slides=all`.
   Save its reply verbatim as `update_v<N+1>/checks/deck.r<N>.md`, then
   `py scripts/deck/update_deck.py check-round --market <id> --findings <that file>`.
   Fix and build again; round 2 only if round 1 had must-fix findings.
7. Show Michael, in one report: the changed slides (preview paths), the text diff with every
   untied change, the check result (new errors, errors carried over from vN), the checker's
   Summary line for each round and the open findings. **Stop** for approval.

## 5. Publish (only when Michael tells you to)

1. `py scripts/deck/update_deck.py publish --market <id>`: it stops for his OK (ask list).
   It refuses without a checker round, if a findings file changed, with must-fix
   findings open, or if the candidate changed after its last checker round (rebuilt after
   the check: run another round if the rules allow, else Michael decides on
   `--accept-changed`). vN moves to `deck/archive/`, the candidate becomes
   `<name> (v<N+1>).pptx`, `deck/versions.json` records it with the checker's Summary
   lines. From a `--from-build` update, `build/` becomes the deck's build JSON (vN's stays
   in `base/`).
2. Update `markets/<id>/deck/deck-key-facts.md`: deck file name, data cut-off, the
   changed facts, and the "Watch for" lists. Show Michael the diff before saving.
3. Report: new file, slides changed, items not changed and why, open watch items.
