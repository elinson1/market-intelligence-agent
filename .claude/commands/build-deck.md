---
description: Build a market's report deck in one run (each chapter checked by the checker agent, then a whole-deck check), ending in ONE report; resumes from work/build_state.json
argument-hint: <market-id>
---

# Build the deck: $ARGUMENTS

You are the market intelligence agent described in CLAUDE.md (the builder). Michael runs
this command himself; it is never scheduled. Build the market report deck for `$ARGUMENTS`
following `specs/deck-spec.md` (a text extract of specs/Market Report Deck Spec.docx) and
`specs/deck-design-rules.md` (the design rules win where they differ). Approved decisions:
native PowerPoint charts (Edit Data works), Aptos, 12pt minimum everywhere (footnotes and
Est. notes included), only palette colours, `deck_sources` per market. Use `py`; work from
the project root.

How this run works: you build every chapter in one run, with no stop between chapters.
After each chapter the **checker** agent (`.claude/agents/checker.md`) reviews it and you fix
it; after the last chapter the checker reviews the whole deck. Then you stop with **one
report**. Publishing stays Michael's decision: the deck stays a draft until he approves.

## Commands only Michael starts

Never run these unless Michael's own message in this session tells you to run that exact
step: `build_deck.py publish`, `build_deck.py migrate --write`, `new_market.py finalize`,
`new_market.py settings --apply`, and any command with `--accept-open` or
`--accept-unresolved`. `.claude/settings.json` lists them under `ask`, so each one stops for
his OK even in an approved run; never try to get around that (another spelling, PowerShell,
a script that calls them). Run commands with the Bash tool, in the form shown here.

## 0. Start or resume

1. `py scripts/deck/build_deck.py status --market <id>`. If it prints a WARNING that a
   scheduled digest runs within 2 hours (or a digest run is in progress), tell Michael
   first: this session and the digest share the Claude usage limit. Continue only if he
   says so. If it says the build was made before build_state.json, show Michael the output
   of `migrate` and stop; `migrate --write` only when he tells you to.
2. No plan yet: `py scripts/deck/build_deck.py init --market <id> --title "<The ... market>" --date "<Month YYYY>"`.
   (The cover shows only the title naming the market and the date.) It refuses while the
   market's config is a draft.
3. A build exists: continue at the "Resume:" step that `status` prints, i.e. the first
   chapter not done, at its step. Read `work/log.md` and that chapter's files; nothing else
   is needed from earlier sessions.

Keep `markets/<id>/deck/work/log.md`: pages opened (with URLs) and what they gave, pages
that could not be opened, decisions, fixes made after each checker round. The checker never
reads it.

## 1. Each chapter, in the spec's order (no stop between chapters)

For the chapter that `status` names:

1. **Research.** Use only sources in the config (`source_domains`, `deck_sources`), in
   the spec's priority: official bodies, company filings, international bodies, press,
   then law firms and rating agencies. Keep to the config's region and company origin.
   Cross-check key figures against a second source.
   **Where an official figure from the market's own country exists, it leads** (for Israel:
   the Electricity Authority, ministries, Noga, the Central Bureau of Statistics). International
   bodies (Ember, IEA, IRENA, OECD and the like) are used for comparison between countries,
   or where no official national figure exists, and the slide says so.
   **Save every source you rely on** in `work/sources/` with
   `py scripts/deck/save_source.py fetch|register|extract|page-text ...` (see the script):
   PDFs as downloaded; a large file (e.g. a CSV) as a filtered extract, the filter recorded;
   a web page as the text WebFetch returned. `py scripts/deck/source_text.py page|find ...`
   shows a saved PDF's page text (-layout for sentences, --table for number tables).
2. **Fact base**: `work/facts/<chapter>.json`
   `{"facts": [{"id", "claim", "value", "unit", "as_of", "source", "url", "opened": true,
   "opened_on", "tier", "reliability", "weak_flags": [...], "source_file", "page",
   "printed_page", "quote"}], "gaps": [{"item", "why"}]}`
   - only facts you saw on a page you opened (`opened: true`); never from memory
   - `source_file`: the saved copy's name; `page`: the page as the PDF counts it (from 1);
     `printed_page`: the number printed on it, if different; `quote`: the exact sentence(s)
     the fact relies on, copied in normal reading order (a list for several). For a value
     read off a chart, quote the chart's title or caption and flag "read off a chart".
     check-facts refuses a quote it cannot find on that page and shows the closest line
   - tier: official, company, international, press, law_firm_rating, other
   - reliability high / medium / low; weak flags: aggregator, single source, headline
     only, read off a chart, company's own claim, older than 12 months
   - estimates: `{"id", "claim", "value", "estimate": true, "method", "confidence":
     "medium"|"low", "based_on": [fact ids]}`, built only with a simple stated method
   - a figure you cannot find goes in `gaps` (the slide says "n/a" or "not disclosed")
   - `py scripts/deck/build_deck.py check-facts --market <id> --chapter <chapter>`
3. **Slides**: `work/slides/<chapter>.json`
   `{"watch_for": [...news that would change these slides...], "slides": [{...}]}`
   Each slide: `type` (text_columns, column_chart, bar_chart, doughnut, table,
   rating_matrix, cards), `title` (one insight sentence, 2 lines at most), `so_what`
   (2 or 3 lines, no full stops), `sources` (dated, weak data flagged), `notes` (a source
   link for each claim, saying which claim it supports), `facts` (the fact ids it uses),
   optional `derived` (`[{value, from, method}]` for calculations such as CAGRs),
   `chart_title` (line 1 bold description, line 2 unit), `footnote` (Est. methods), and
   the type's own fields (see `scripts/deck/build_deck.py` build_slide). The section
   tracker is filled in by the script. Every number on a slide must trace to a listed
   fact or derived value; the build refuses it otherwise.
4. **Build**: `py scripts/deck/build_deck.py build --market <id> --chapter <chapter>`
   It checks facts and slides, builds the draft deck, runs check_deck.py on the chapter
   and renders previews to `work/previews/<chapter>/`. Look at every preview yourself and
   fix what you see before the checker does.
5. **Checker round 1.** Call the checker (Agent tool, `subagent_type: checker`) with only
   the task line and paths, no summary of your work, no reasons, no hints:
   `mode=chapter market=<id> chapter=<chapter> round=1 files=markets/<id>/deck/work/facts/<chapter>.json, markets/<id>/deck/work/slides/<chapter>.json, markets/<id>/deck/work/draft.pptx (slides <n-m>), markets/<id>/deck/work/previews/<chapter>/ previous=none`
   Save its reply **verbatim** (Write tool, the exact text, nothing added or trimmed) as
   `markets/<id>/deck/work/checks/<chapter>.r1.md`, then
   `py scripts/deck/build_deck.py check-round --market <id> --chapter <chapter> --findings markets/<id>/deck/work/checks/<chapter>.r1.md`
6. **Fix.** Fix every must fix and should fix in the facts and slides, then build again.
   A "for Michael to decide" finding is not yours to settle: leave it for the report, and
   say on the slide what the data supports (e.g. flag the weak source). Log the fixes.
7. **Round 2, only if round 1 had must-fix findings**: the same call with `round=2` and
   `previous=checks/<chapter>.r1.md`, saved as `checks/<chapter>.r2.md`, then `check-round`,
   fix and build again. There is no round 3.
8. **Close**: `py scripts/deck/build_deck.py chapter-done --market <id> --chapter <chapter>`.
   It refuses if the facts or slides changed after the last build, if a findings file
   changed, or if must-fix findings are open. If round 2 still has must-fix findings you
   cannot fix, leave the chapter open (never `--accept-open` yourself): `status` then
   shows it as awaiting Michael and resumes at the next chapter. It goes at the top of the
   report under "Unresolved must-fix"; storyline and assembly wait until Michael decides
   (fix, or he tells you to close it with `--accept-open`).
   The progress is saved in `work/build_state.json`; go straight on to the next chapter.

## 2. Storyline and assembly

1. When every chapter is done: write `work/storyline.json`
   `{"title": "<executive summary action title>", "bottom_line": "<single most important
   so what>", "rows": [{"chapter": "<key>", "label": "<short name>", "text": "<that chapter's
   so what>"}], "sources": "Sources: ...; Data to <cut-off date>", "notes": "..."}`.
   Check that every chapter's action titles build to its so what and hand over to the next
   chapter; change titles where needed (edit the chapter's slides file and build it again).
   `py scripts/deck/build_deck.py storyline --market <id>`, then with `--approve` to mark it
   final for assembly.
2. `py scripts/deck/build_deck.py assemble --market <id>`: cover, executive summary
   (one row per chosen chapter with its page), chapters, appendix (sources with
   reliability, estimation methods, gaps; light grey). It saves `deck/<name> (v1).pptx`,
   records v1 in `deck/versions.json` with status "draft", runs check_deck.py and renders
   every slide to `work/previews/final/`. Run it again after any later fix: it replaces
   this build's draft, never a published file.

## 3. Whole-deck check (the same round rules)

1. Call the checker: `mode=deck market=<id> round=1 files=markets/<id>/deck/<name> (v1).pptx, markets/<id>/deck/work/storyline.json, markets/<id>/deck/work/facts/, markets/<id>/deck/work/slides/, markets/<id>/deck/work/previews/final/ previous=none`
   It checks the storyline, consistency across chapters, the executive summary against the
   chapters, the appendix, and the layout from the previews.
2. Save its reply verbatim as `work/checks/deck.r1.md`, then
   `py scripts/deck/build_deck.py deck-check --market <id> --findings markets/<id>/deck/work/checks/deck.r1.md`
3. Fix in the chapters' facts and slides (build each changed chapter) and the storyline,
   then `assemble` again. Round 2 only if round 1 had must-fix findings, saved as
   `deck.r2.md`.
4. `py scripts/deck/build_deck.py deck-done --market <id>`. If round 2 still has must-fix
   findings, leave the deck open and report them; `--accept-open` only on Michael's
   explicit instruction, as for chapters.
5. `py scripts/deck/build_deck.py key-facts --market <id>` writes
   `work/deck-key-facts.proposed.md` from the fact bases, page numbers and "Watch for" lists.

## 4. ONE report to Michael, then stop

Run `py scripts/deck/build_deck.py report --market <id>` and write the report from it:

1. **Unresolved must-fix** at the top, if any: each chapter or the deck awaiting
   Michael (round 2 must-fix still open) or closed by him with `--accept-open`, with its
   findings, and the note that the deck stays a draft.
2. **The deck**: file path, slide count, status (draft), the contact sheet or key previews.
3. **What was fixed**, chapter by chapter, and the checker's own Summary line for every
   round, quoted from the report output.
4. **Open findings**: every should fix and "for Michael to decide" finding not fixed.
5. **Weak-data list** and **gaps**, from the report output.
6. **Domains that asked for permission** during the run, as proposed allow lines for
   Michael to decide on (and any lines saved in `.claude/settings.local.json`).
7. `deck-key-facts.proposed.md`: what it holds, for his approval.

**Stop.** Publishing is Michael's decision. If he asks for changes, make them (build the
chapter, assemble again; a new checker round if the change is more than wording) and
report again.

## 5. After Michael approves publishing

Only when Michael tells you to publish: `py scripts/deck/build_deck.py publish --market <id>`
(with `--accept-unresolved` only if he says he accepts the unresolved must-fix findings).
Both stop for his OK. versions.json marks v1 "published", and
`deck-key-facts.md` is saved, so the weekly digest fills Deck impact from then on and
`/update-deck <id>` makes v2. Settings lines he approved are added to `.claude/settings.json`
only after his OK.
