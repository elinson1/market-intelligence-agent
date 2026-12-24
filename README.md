# Market Agent

A market intelligence agent that runs inside [Claude Code](https://claude.com/claude-code) on Windows. For each market you set up, it:

- **Collects news daily** from RSS feeds and Google News, using only the sources you approved.
- **Emails a weekly digest** with sources and links, and a list of slides the news may affect.
- **Builds and updates a PowerPoint market report** with native, editable charts and a source for every number.

It uses your Claude subscription through Claude Code, not a Claude API key.

## Examples

**Market report** (three of its 40 slides)

![Market size slide with two charts and a So what panel](examples/images/report-market-size.png)

| Segments | Risks |
|---|---|
| ![Segments slide with a doughnut chart and a table](examples/images/report-segments.png) | ![Risk matrix slide](examples/images/report-risks.png) |

**Weekly digest** (top of the email)

<img src="examples/images/weekly-digest.png" alt="Weekly digest email with top news, explanations and source links" width="600">

**Full files**

- [Weekly digest: Israeli credit, 13 to 19 December 2026](examples/israeli-credit-digest-2026-12-23.html) (shortened: one story and the internal run note were removed). Download it and open it in a browser.
- [Market report: Israeli renewable energy, December 2026](examples/israel-renewables-report-2026-12.pptx)

> The examples were generated with AI from public sources. They reflect the information available on their dates, may contain errors, and are not investment advice.

## How it works

```
Daily:   approved sources -> collect_news.py -> weekly news file
Weekly:  news file -> Claude writes the digest -> automatic checks -> Gmail
Report:  approved sources -> Claude builds each chapter -> checker agent reviews -> you publish
```

- **You stay in control.** New sources, report versions and scheduled tasks all wait for your approval.
- **A separate checker agent** reviews the market setup and the report. It reports problems but never edits.
- **Failures are not silent.** If a weekly run fails, you get an alert email. If the PC is offline, the alert is sent later.

## Requirements

- Windows, with Python 3.12 and the `py` launcher
- [Claude Code](https://claude.com/claude-code), signed in with a Claude subscription
- [Git for Windows](https://git-scm.com/download/win), which also provides the `pdftotext` tool used to read PDFs
- Microsoft PowerPoint, to render slide previews
- A Gmail account with 2-Step Verification, to send the emails

## Setup

1. Clone the repository, open PowerShell in its folder and install the Python packages:

   ```powershell
   py -m pip install -r requirements.txt
   ```

2. Create your settings file:

   ```powershell
   Copy-Item .env.example .env
   ```

   Fill in the Gmail address, a Gmail [app password](https://support.google.com/accounts/answer/185833) and the recipients. The Claude token is optional. `.env` is ignored by Git; never commit it.

3. Run `claude` once in the folder and accept the trust prompt. Scheduled runs need this.

## Usage

Run these commands inside Claude Code:

| Command | What it does |
|---|---|
| `/new-market <id> "<Market name>"` | Sets up a market: scope questions, sources, a test digest and one report for approval |
| `/digest <id>` | Builds the weekly digest without sending it |
| `/build-deck <id>` | Builds the market report, or resumes an unfinished build |
| `/update-deck <id>` | Proposes updates to the report and changes only the slides you approve |

Two market configurations are included: `israeli-credit` and `israel-renewables`. Their collected news and full working files are not.

You can also run the weekly process from PowerShell:

```powershell
# Collect news
py scripts/collect_news.py --market israeli-credit

# Full weekly run, saved as an .eml file in logs/ instead of being sent
py scripts/run_digest.py --market israeli-credit --dry-run

# Full weekly run that sends the email
py scripts/run_digest.py --market israeli-credit
```

`/new-market` can also prepare the Windows scheduled tasks for the daily collection and the weekly digest. They are created only after you approve them.

## Project structure

```
.claude/     Commands, the checker agent and permissions
scripts/     News collection, digest, email and report tools
specs/       Rules for the digest and the report
markets/     One folder per market; only config.yaml is in the repository
examples/    Sample outputs
CLAUDE.md    The agent's main instructions
```

## Tests

Each file in `scripts/tests/` runs on its own:

```powershell
py scripts/tests/test_sources.py
```

The tests use made-up market data from `scripts/tests/fixtures/` and send no email. `test_no_hang.py` briefly opens a console window, and `test_deck_tools.py` and `test_new_market_build_deck.py` start PowerPoint, so close PowerPoint before running those two.

## Good to know

- The instructions and some scripts refer to the user as "Michael", the agent's original user. The checker's summary line depends on that name, so do not simply search and replace it.
- The included configurations and the search settings were built for Israeli markets, in Hebrew and English.
