<!-- Text extract of specs/Market Report Deck Spec.docx for readers that cannot open .docx.
     The .docx is the master. source-sha256: e23d8a858ccc05733f23510f0f0e6dae3f3a593994f1de54b2b3f0f76d672cf8
     If the .docx changes, re-extract this file (a test checks the hash). -->

## Market Report Deck Spec (general)

Nov 23, 2026 · @Michael

### Purpose and how to use

This is the single spec the agent follows to build a market report deck for any market. It combines the Market Report Spec with the deck design rules agreed on 18–19 November 2026; where the two differ, the design rules win and the change is noted. Everything market-specific (sources, official bodies, players, metrics, the country comparison metric) comes from the market config.
- Markets so far: Israeli credit (pilot), renewable energy (next)
- Default reader: a strategy consultant who needs to understand the market quickly
- Optional config field audience lets the agent focus the deck on a specific client
- Base deck: 18 slides, up to about 22 or more with optional slides, plus the appendix

### Slide template

Every content slide has the same six parts, in the same places.

| Part | Rule |
|---|---|
| Section tracker | Small bold teal label above the title, 12pt, in capitals: the chapter name, then the position when the chapter has more than one slide (e.g. "MARKET SIZE AND GROWTH · 1 OF 2"). Never write "(optional)" in it |
| Action title | One sentence stating the main takeaway, Deloitte style, no more than 2 lines. Must offer real insight, never the obvious |
| Main body | One chart, or two side by side when they support the same message. Can also be a few short bullets. No full stop at the end of bullets |
| So what box | On the right side, 2 to 3 lines on the implications for the reader. No full stop at the end of its sentences |
| Sources line | At the bottom, with dates, flagging any weak or unverified data |
| Slide number | Bottom right, on every slide except the cover |
| Speaker notes | On every slide: a source link for each claim, with a clear note of which claim it supports |

Estimates. Label every estimate "Est." and show it in italics, with a footnote in the smallest text size (12pt, italic) explaining how it was calculated, and the full method in the speaker notes.
Must be interesting. Titles that offer real insight, a variety of visuals, real examples (named players, deals and figures), and a storyline that runs through and between chapters.

### Look and formatting

One font, one blue-and-teal palette, and fixed writing conventions across the whole deck.

| Topic | Rule |
|---|---|
| Font | Aptos throughout |
| Font size | At least 12pt throughout; sources and footnotes are the smallest text (spec asks 9pt; the Slides format minimum is 12pt) |
| Colours | Shades of blue by default, teal for extra contrast. Clean, minimal design unless requested otherwise |
| Units | B for billion, M for million, T for trillion (NIS 2,450B, $6.0B, NIS 109M) |
| Punctuation | No em dash; use "," or "-". No full stop at the end of bullets or So what text |
| Cover | White background, light-coloured graphic or image. Only the title (naming the market), the date and the graphic, no other text. Current layout: title and date on the left under a short teal bar; pale-blue panel on the right with a rising bar chart and teal trend line |
| Backgrounds | Content slides on the standard light background. Implications and opportunities chapter: no background colour. Appendix: light grey |
| Bold names | Names in the first column of a table (entrants, technologies) in bold |
| Card rows | Titles of cards in one row have the same number of lines (pad with empty lines) |
| Logos | Use company names as text by default. Add logos only when licensed logo files are supplied in the market config; the agent never downloads logos itself |

#### Colour palette

Use only these colours, so every deck looks the same.

| Name | Hex | Use |
|---|---|---|
| Navy | #0B2545 | Action titles, So what box, the strongest or largest data series, "Strong" cells |
| Blue 1 | #1F4E8C | Second data series; second-largest share |
| Blue 2 | #2F63A8 | Third data series; dates on the cover |
| Blue 3 | #6E9BD1 | Fourth data series; comparison bars (e.g. peer-country or OECD average) |
| Blue 4 | #A9C6EA | Forecast and estimate bars, "Weak" cells |
| Blue 5 | #D3E3F5 | Lightest series, table header rows, card borders |
| Teal | #0B6E72 | History bars, section tracker, accent lines, "High" impact labels |
| Light teal | #7CC6C2 | So what heading and box edge, accents on dark backgrounds |
| Grey | #9AA3AD | Every "Other" category |
| Body text | #3A4A5C | Body text on light backgrounds |
| Muted text | #55667A | Labels, footnotes, sources, slide numbers |
| Slide background | #F5F7FA | All content slides, including implications and opportunities |
| Appendix background | #ECEEF0 | Appendix slides |
| Cover background | #FBFCFD | Cover, with a #EEF3F9 panel behind the graphic |
| Chart titles | #000000 | Chart title text and the rule underneath |

In ordered colour scales (share, profit, size), use navy for the highest value and step down through Blue 1 to Blue 5.

#### Layout and sizes

Slides are 16:9. Measurements are for a standard 13.33 × 7.5 inch slide.

| Element | Position and size | Font |
|---|---|---|
| Margins | 0.9 inch left and right; 0.67 inch top; 1.1 inch bottom (room for the footer row) | n/a |
| Section tracker | Top of the content area, left | 12pt bold, teal, capitals |
| Action title | Under the tracker, full width, 2 lines at most | 20pt bold, navy |
| Main body | Below the title, left of the So what box; charts centred vertically | Body 12–14pt, body text colour |
| So what box | Right side, about 25% of the content width (2.9 inches), full body height; navy fill with a light-teal left edge | Heading 14pt bold light teal; text 14pt, near-white |
| Chart title block | Top of each chart | 14pt black; line 1 bold, line 2 regular; black rule under it |
| Big numbers (KPI cards) | Inside cards | 28pt bold, navy |
| Footnotes and Est. notes | Bottom of the main body | 10pt italic, muted |
| Sources line | Bottom left, one row, 0.36 inch above the slide edge | 12pt, muted |
| Slide number | Bottom right, same row as the sources line | 12pt bold, muted |
| Cover | Title and date left; graphic panel on the right 45% | Title 52pt bold navy; date 22pt bold teal |

Leave at least 0.25 inch between the main body and the So what box. Don't shrink text below 12pt to fit; cut words or split the slide instead.

### Charts and visuals

Every chart carries the same title block and follows the same colour and layout rules.

| Topic | Rule |
|---|---|
| Chart title | 14pt, black. Line 1: bold description. Line 2: unit or currency, not bold. Black line under the title |
| Two charts on a slide | Dashed line between them, tops aligned. Both title blocks have the same number of lines (pad the shorter with an empty line) |
| Vertical position | A chart that doesn't fill the slide height is centred vertically |
| Part-year data | When part of a year is actual and the rest estimated, split the bar into actual to date and the estimated remainder |
| History vs forecast | History in teal, forecast in light blue, with CAGR arrows above each period |
| "Other" category | Medium grey in every chart |
| Doughnut / share charts | Darker blue = larger share (overrides the spec's "darker = faster growth"). Total market value in the centre; each slice shows its share and CAGR |
| Value chain | Left-to-right chevrons, a different colour for every step; darker = more profitable |
| Competitor matrix | Players × products. Coloured cells only, no text inside: dark blue = strong, light blue = weak, white = not offered. Legend above the matrix as coloured cells labelled Strong / Weak / Not offered; no legend below, only a footnote on how ratings were made |
| Trend boxes | Impact rating aligned to the bottom of each box |

### Data and sourcing

Every number on a slide must trace to a source the agent actually opened; if it can't, the number doesn't go in. Use only the sources listed in the market config.
Source priority (use the highest available, and cross-check key figures against a second source):
- Official bodies listed in the market config: central bank, statistics office, regulators and ministries
- Company filings and results: annual reports, investor presentations, stock-exchange reports
- International bodies: e.g. OECD, BIS, IMF, World Bank, IEA, as relevant to the market
- Established financial and industry press listed in the config, for deals, decisions and quotes
- Law-firm and rating-agency updates for regulation and risk detail
- Aggregators, rankings, blogs and single-source headlines: last resort, always flagged as weak
What counts as weak data (flag it in the sources line and the speaker notes):
- Comes from an aggregator or ranking site rather than the original filing
- Has only one source, or the agent couldn't open the page and saw only a headline or snippet
- Was read off a chart rather than taken from a table or text
- Is a company's own unaudited claim (e.g. customer numbers, AI usage figures)
- Is more than 12 months older than the report date
Missing data. Never invent a number, a quote or a source. If a figure isn't available, say so on the slide ("not disclosed" or "n/a") and list it as a gap in the appendix. Don't fill gaps from memory.
Data cut-off. State the cut-off date in the executive summary's sources line (the cover carries no text beyond title and date) and in the appendix (e.g. "Data to 10 Nov 2026"). Use the latest full year as the base year and the latest published quarter for the most recent figures.
Estimates. Build them only with a simple, stated method (e.g. latest actual plus a stated growth rate; share of a known total; extrapolating a reported trend). Base every assumption on a sourced figure. Show the method in the footnote and the full calculation in the speaker notes and the appendix. Rate each estimate's confidence (medium or low) in the appendix.

### Storyline

The deck argues one main point, and every chapter adds to it.
- Once the fact base is gathered, write the executive summary's bottom line first: the single most important so what for the reader
- Pick the 5 to 7 chapter so whats that support or test that bottom line
- Write each chapter so that its action titles build to its so what, and its last slide hands over to the next chapter
- Link back explicitly where chapters connect (e.g. a risk that threatens a growth driver names the slide where the driver appears)
- Close with implications that answer the bottom line for each player type
- Re-read the executive summary last and make sure every bullet matches what its chapter actually shows

### Chapters and slides

The deck runs in this order; optional slides appear only when their trigger applies.

| Chapter | Slides | Content |
|---|---|---|
| Cover | 1 | Title naming the market, the date and a graphic (see Look and formatting) |
| Executive summary | 1 | Action title summing up the market. 5 to 7 bullets, one per chapter, each giving that chapter's main so what, with a chapter icon linking to the chapter. Bottom line with the single most important so what |
| Market definition and scope | 1 | Definition, what's included and excluded, geography, time period, glossary |
| Market size and growth | 2 | Slide 1: current size, history and forecast as a column chart with CAGR arrows. Slide 2: growth by segment and a comparison against other countries, using the comparison metric set in the market config (e.g. credit-to-GDP vs OECD for credit; renewables' share of electricity vs peers for renewable energy) |
| Segments and products | 2 | Slide 1: doughnut with total value in the centre, each slice with share and CAGR. Slide 2: deep dive into the 2 or 3 most interesting segments: products, pricing and margins, who's winning |
| Value chain | 1 | Chevron flow of the steps, player logos under each step, each step's share of chain profit (Est., with a calculation footnote) |
| Key players and market share | 3 + 1 optional | Slide 1: market shares and how they changed over 3 to 5 years, with logos. Slide 2: profiles of the top 5 or 6 players (logo, size, focus segments, strategic moves, one-line take). Slide 3: players × products competitor matrix. Optional, new entrants: logo, short description, HQ, activity, last year's revenue, operating margin, value proposition where it already operates, stage and expected timing; every entry sourced |
| Trends and growth drivers | 2 | Slide 1: grid of 4 (2×2) or 6 (3×2) boxes, each with icon, title, one line of evidence and an impact rating. Slide 2: deep dive into the 1 or 2 most important trends |
| Technology and innovation | 1 + 2 optional | Optional general slide: 2 to 4 key technologies with maturity, who's adopting and what it changes, no mention of AI. Optional deep dive: only when one technology is transforming the market. AI slide (always): what's happening today (real evidence) and what could come next (Est.), with the future impact and what players need to rethink |
| Regulation | 1 + 1 optional | Current regulatory picture plus what's coming. Deep dive only for a game-changing regulation (e.g. IFRS 17) |
| Risks | 1 + optional deep dives | Likelihood × impact matrix with 5 to 8 numbered risks, coloured by type (4 to 5 types, blue and teal palette). One-line explanation per risk, including which players are exposed. A deep dive for every risk that is both highly likely and high impact |
| Implications and opportunities | 2 | Slide 1: 3 to 5 takeaways, each linked to its chapter. Slide 2: opportunity map (attractiveness × ability to win) framed by player type: incumbents, new entrants, investors |
| Appendix | As needed | Sources with a high/low reliability rating, estimation methods, supporting data, glossary |

### Pre-publish checklist

The agent runs this check on every deck before handing it over.
- ☐ Every action title is one insight sentence, 2 lines at most
- ☐ Every content slide has a So what box, a dated sources line and a slide number
- ☐ Speaker notes link a source to each claim
- ☐ Every estimate is italic, labelled "Est." and footnoted
- ☐ Weak or unverified data is flagged on the slide
- ☐ Units use B, M and T; no em dashes; no full stops at the end of bullets or So what text
- ☐ Every chart has the black two-line title block with a rule underneath
- ☐ Paired charts have a dashed divider, aligned tops and equal title lines
- ☐ "Other" is grey; share charts get darker with size
- ☐ Font is Aptos throughout, nothing below 12pt
- ☐ Cover has only the title, date and graphic; appendix is light grey
- ☐ Every number traces to an opened source from the market config; nothing filled from memory
- ☐ Research kept to the config's market region and company origin
- ☐ Data cut-off date stated in the executive summary and appendix
- ☐ Only palette colours used
- ☐ Executive summary bullets match what each chapter shows
