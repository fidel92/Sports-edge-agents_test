# Data governance

How Sports Edge Agents gets its data, what it keeps, who may see it, how its quality is checked, and how
the rules change. The rules marked **enforced** are checked by code. Those marked **policy** depend on
people following them.

Terms summaries were read on 29 Nov 2026. They are a team member's reading, not legal advice, and providers
change their terms, so re-check them at each review (see [Review](#review)).

Contents: [Roles](#roles) · [Sources](#sources) · [Catalog](#catalog) · [Access](#access) ·
[Retention](#retention) · [Quality](#quality) · [Lineage](#lineage) · [Schema changes](#schema-changes) ·
[Incidents](#incidents) · [NIST alignment](#nist-alignment) · [Open decisions](#open-decisions) · [Review](#review)

---

## Roles

The owner tags are the areas from [PLAN.md](../PLAN.md). Write a person's name next to each tag when the
team assigns them.

| Role | Area | Responsible for |
| --- | --- | --- |
| Source owner | **B** Enrichment | Ingest code in `data/`, the [source register](#sources), checking each provider's terms |
| Quality owner | **C** Evaluation | `data/validate.py`, `model.evaluation audit`, deciding when a warning should become an error |
| Platform owner | **D** Deployment | Secrets, the hosted app, the GitHub Actions that write `collected/` |
| Agent owner | **A** Agent design | The decision log (`agent_runs`, `tool_calls`) and the guardrail that relies on it |
| Data steward | any one person | Runs the [review](#review), records the decisions below, approves a new source |

A **new data source** needs the data steward's approval and a row in the source register before its ingest
code is merged (**policy**).

## Sources

The project reads five external sources. It never writes to them and never places bets.

| Source | What we take | Code | Key | Cadence | Stored in | Rebuildable |
| --- | --- | --- | --- | --- | --- | --- |
| nflverse ([nflverse-data](https://github.com/nflverse/nflverse-data)) via `nfl_data_py` | Schedules, results, play-by-play (team EPA), QB logs, starting QBs, closing lines, injury reports | `data/nflverse.py`, `data/injuries.py`, `data/injury_load.py` | none | every refresh | `games`, `team_stats`, `player_logs`, `game_qbs`, `game_injuries`, `odds` (source `nflverse`), `rag_docs` (kind `injury`), `name_map` | yes |
| [The Odds API](https://the-odds-api.com) | Live moneylines from many sportsbooks | `data/odds_api.py` | `ODDS_API_KEY` | scheduled refreshes, 1 credit each (free tier 500 a month) | `odds` (source `odds_api`), `collected/odds_api.csv` | **no**: past prices cost extra |
| [Kalshi](https://kalshi.com) public market data | Game-winner contract bid, ask, last, volume | `data/kalshi.py` | none | scheduled refreshes | `exchange_quotes`, `collected/exchange_quotes.csv` | **no** |
| [Polymarket](https://polymarket.com) Gamma API | Game-winner market bid, ask, liquidity | `data/polymarket.py` | none | scheduled refreshes | `exchange_quotes`, `collected/exchange_quotes.csv` | **no** |
| News RSS: ESPN, CBS Sports, NBC Sports (PFT), Yahoo Sports | Headline, the feed's own summary (at most 500 characters), link. Never the full article | `data/news.py` | none | scheduled refreshes | `rag_docs` (kind `news`), `collected/news.csv` | **no**: feeds show only recent items |

Two services also process our data. Neither is a data source:

| Processor | What it receives | Control |
| --- | --- | --- |
| Anthropic API (Claude Agent SDK) | Questions, tool results, injury and news text sent to the agents | `ANTHROPIC_API_KEY` in secrets. Use a key with a spend limit ([HOSTING.md](HOSTING.md)) |
| GitHub (private repo, Actions) and Streamlit Community Cloud | The repo including `collected/`, and the hosted database | Collaborator access. Secrets are never in the repo |

### Terms of use, per source

| Source | What the terms say (as read 29 Nov 2026) | Our use | Status |
| --- | --- | --- | --- |
| nflverse | The nflverse-data releases are listed as licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) ([package metadata](https://nflverse.r-universe.dev/nflversedata)). CC BY requires attribution. FTN participation data is CC BY-SA 4.0. We do not load it | Stored, used for the model, shown in the app | **Action**: add an nflverse credit to the README and the app footer |
| The Odds API | The [terms](https://the-odds-api.com/terms-and-conditions.html) mainly prohibit reselling the data as a raw feed or competing product. Attribution is not required | Prices stored in the private repo. Picks and probabilities derived from them are shown in the app | Looks compatible. **Do not** publish `collected/odds_api.csv` or offer it as a download |
| Kalshi | The [Developer Agreement](https://kalshi-public-docs.s3.amazonaws.com/Kalshi-Developer-Agreement.pdf) (v1.1) limits API use to a member's own trading (§3). It prohibits collecting, caching or storing API data for any other purpose, and sharing it with third parties without written authorization (§3.1). It requires users to be Kalshi members (§4.1.1) | Quotes stored, committed to `collected/` and shown in the public Predictions tab | **Open risk**: see [decision 1](#open-decisions) |
| Polymarket | The [Terms](https://polymarket.com/tos) (effective 11 Aug 2026) prohibit using bots or crawlers to scrape data from the site or its features (§4.2). They also prohibit giving data to market data distributors without a written agreement (§4.2). The licence is personal and limited (§5.1). The [docs](https://docs.polymarket.com/api-reference/introduction) say the Gamma API is public and needs no authentication | Public Gamma API read on a schedule. Quotes stored, committed and shown | **Unclear**: see [decision 2](#open-decisions) |
| News RSS | The publisher sites' terms give a personal, non-commercial licence (for example [NBC Sports](https://www.nbcsports.com/terms-use)). We store only what each feed publishes, with the link | About 3,500 headlines and summaries committed, used as agent context | **Check** ESPN, CBS and Yahoo terms, and see [decision 3](#open-decisions) |

## Catalog

Every table in `contracts/schema.sql`. The classification decides who may see a table and how long it is
kept.

**Classes:**

- **open**: openly licensed (nflverse). Attribute it.
- **third-party**: another company's data under its terms. Do not redistribute it.
- **derived**: computed by this project.
- **user**: text a person typed.
- **operational**: logs of what the system did.

| Table | Holds | Origin | Class | Exported to `collected/` | Rebuildable | Owner |
| --- | --- | --- | --- | --- | --- | --- |
| `games` | Schedule, kickoff (naive UTC), score, status | nflverse | open | no | yes | B |
| `team_stats` | Box score, EPA per play, rest days per team-game | nflverse | open | no | yes | B |
| `player_logs` | QB stat lines (JSON) | nflverse | open | no | yes | B |
| `game_qbs` | Starting QB per team-game | nflverse | open | no | yes | B |
| `game_injuries` | Snap-weighted injury burden per team-game | derived from nflverse | derived | no | yes | B |
| `name_map` | Source names to canonical ids | code | derived | no | yes | B |
| `odds` | Price snapshots, one side of one market at one book. Append-only | nflverse (closing lines), The Odds API (live) | open / third-party by `source` | `odds_api.csv` (source `odds_api` only) | nflverse rows yes; `odds_api` rows **no** | B |
| `exchange_quotes` | Kalshi and Polymarket quotes. Append-only, written only when a price changes | Kalshi, Polymarket | third-party | `exchange_quotes.csv` | **no** | B |
| `rag_docs` | Injury reports (kind `injury`) and news (kind `news`) as text | nflverse, RSS | open / third-party by `kind` | `news.csv` (kind `news` only) | injury yes; news **no** | B |
| `slate_snapshots` | Pre-kickoff market and model view per game side. Append-only | derived | derived | `slate_snapshots.csv` | **no** (point in time) | C |
| `agent_runs` | One row per question: question, answer, versions, tokens, cost | app and scheduled runs | **user** (`question`, `final_answer`) + operational | `agent_runs.csv` (not demo, not synthetic) | **no** | A |
| `tool_calls` | Every tool call: agent, arguments, result, source, latency | agents | operational | `tool_calls.csv` (runs exported above) | **no** | A |
| `picks` | Value picks from "Ask the agents" | agents and guardrail | derived | no (local only) | no | A |
| `pick_outcomes` | Grades of `picks` | `model.grading` | derived | no | yes, from `picks` | C |
| `game_predictions` | One winner pick per game per weekly run, with the market baseline beside it | `agents.predictor` | derived | `game_predictions.csv` | **no** | A |
| `game_prediction_outcomes` | Grades and Brier scores | `model.prediction_grading` | derived | no | yes, from predictions and results | C |
| `game_analysis` | The checked verdict and objections behind each prediction | `agents/analysis.py` | derived | `game_analysis.csv` | **no** | A |
| `lessons` | Lessons derived from graded picks. Vetoes are kept in `lessons_vetoed.txt` | `model.memory` | derived | no | yes, from graded predictions | C |

Every table that can hold fake data has `is_synthetic`. Synthetic rows never train a real model, never reach
`collected/` (**enforced**: export filter and `no_synthetic` rule) and live in a separate database file
(`var/sea.duckdb`).

## Access

| Where | Who can read it | Rules |
| --- | --- | --- |
| GitHub repo (private) | Collaborators | `.env`, `.streamlit/secrets.toml` and `var/` are git-ignored (**enforced** by `.gitignore`). Keys live only in repository secrets (**policy**) |
| `collected/` | Collaborators, the scheduled workflows, the hosted app at start-up | Only the workflows write it. People import it and never edit it by hand (**policy**). Every export is checked before it is committed (**enforced**: `data.validate`) |
| Hosted app, locked visitor | Anyone with the URL | Read-only tabs and a replay in a private database (`var/replays/<id>.duckdb`). Never the owner's logged questions (**enforced**, `tests/test_public_mode.py`) |
| Hosted app, unlocked | Whoever has `APP_PASSCODE` | Live runs, capped at `MAX_LIVE_RUNS`. Passcode attempts are limited (**enforced**) |
| Anthropic API | Anthropic, as processor | Send only what the agents need. No personal data is collected |

**Rules for third-party data** (**policy**): do not offer the raw `collected/` files for download from the
public app; do not make the repository public while `collected/` holds third-party data; show derived
values (probabilities, picks) rather than raw feeds wherever possible.

## Retention

| Data | Kept | Why | Status |
| --- | --- | --- | --- |
| `collected/` prices, snapshots, predictions, analyses, runs, tool calls | For the life of the project. Rows are never edited or deleted (**enforced**: `append_only` rule) | Grading, audits and traceability need the history | in force |
| `collected/news.csv` | For the life of the project. Proposed: drop stories older than two seasons | The context server only uses recent stories, and less stored publisher content means less exposure | **proposed** ([decision 3](#open-decisions)) |
| `collected/exchange_quotes.csv` | Depends on [decision 1](#open-decisions) | Kalshi terms | **open** |
| Rebuildable tables (nflverse, grades, lessons) | Rebuilt on every refresh. Not kept in git, except the history snapshot `deploy/history.duckdb.gz` | Reproducible from the source | in force |
| Hosted database (`agent_runs.question` typed by the owner) | Until the host restarts. Download a run to keep it | No durable store yet | in force |
| Visitor replays | Their own `var/replays/<id>.duckdb`, until the host restarts | Isolation from the live database | in force |
| Local `var/` databases | The developer's machine only | Never committed | in force |
| After the course | The team decides whether to archive or delete `collected/`, especially the third-party data | Terms and the purpose end with the course | **open** ([decision 4](#open-decisions)) |

People type free text into "Ask the agents". Do not put personal information in a question. Questions from
the hosted app are never written back to GitHub (only the scheduled runs export runs, and their questions
are generated by code).

## Quality

### Checks on `collected/` (`data/validate.py`, **enforced**)

`python -m data.validate` reads the CSV files directly and needs no database. It runs:

- **in CI** on every push and pull request;
- **in both data workflows**, after the export and before the commit. If it fails, nothing is committed and
  the run fails.

Errors fail the check. Warnings are known, accepted gaps.

| Rule | Severity | What it checks |
| --- | --- | --- |
| `columns` | error | The header is exactly the export's column list from `data/collect.py`, in order |
| `key_not_null`, `key_unique` | error | Every key is present and unique (`import_all` would silently skip a duplicate) |
| `required` | error | NOT NULL columns from `schema.sql` are filled |
| `type` | error | Booleans, integers, numbers and timestamps parse, using the SQL types the import uses |
| `not_future` | error | No capture or creation time is more than a day in the future (catches clock and time zone bugs) |
| `no_synthetic`, `no_demo_runs` | error | No synthetic row and no demo run reaches `collected/` |
| `game_id_format`, `game_id_matches_week` | error | `game_id` is `<season>_<week 2-digit>_<AWAY>_<HOME>`, and agrees with the row's season and week |
| `allowed_values` | error | Values allowed by the schema's CHECK constraints (side, market, venue, basis, status...) |
| `range` | error | Probabilities in (0, 1), quotes in [0, 1], confidence 1-10, tokens, cost and latency not negative |
| `american_price` | error | No American price between -100 and +100 |
| `line_matches_market` | error | A moneyline row has no line, and a spread or total row has one |
| `pick_team_matches_side` | error | `pick_team` is the team on `pick_side` of the `game_id` |
| `json` | error | JSON columns parse, and `trace_call_ids` is a non-empty list |
| `reference` | error | Every tool call belongs to an exported run, and every analysis to a stored prediction |
| `traceable` | error | A prediction whose run was saved traces only to tool calls that were saved too |
| `append_only` | error | With `--baseline`, no row present before the export is missing after it |
| `reference` (predictions, analyses to runs) | warning | Runs before 27 Nov 2026 were never saved, so 42 of 44 predictions cannot be traced. Known gap |
| `bid_below_ask` | warning | A crossed exchange book (bid above ask) |
| `pick_before_kickoff` | warning | A prediction stored after kickoff. Grading ignores it |
| `file_present` | warning | An exported file is missing (a fresh checkout) |

On 29 Nov 2026 the committed `collected/` (15,824 rows in 8 files) passed with 0 errors and the 2 known-gap
warnings.

### Controls that already existed

- **Schema constraints** (`contracts/schema.sql`): CHECK constraints on sides, markets, statuses, prices and
  confidence. `tests/test_schema.py` shows that bad rows are rejected.
- **Contracts** (`contracts/`): Pydantic models validate every pick (`Pick`), agent answer and tool result.
- **Freshness** (`model/freshness.py`): sportsbook prices older than 6 hours lower the confidence cap in code.
  Exchange quotes (24 h) and news and injuries (48 h) are advisory.
- **Guardrail** (`agents/guardrail.py`, `agents/picks.py`): every number in an answer must match a logged,
  successful tool call.
- **Audits**: `python -m model.evaluation audit` (pick timing, duplicates, coverage, regrading,
  traceability) and `agents/eval_controls.py` (which stated rules are enforced in code).

## Lineage

How a number in the app traces back to its source:

```
provider ──► data/<ingest>.py ──► table row (odds.source, rag_docs.kind, captured_at / published_at)
         ──► MCP tool call (tool_calls: agent, args, result, result_source, called_at)
         ──► game_predictions (trace_call_ids, context_doc_ids, model_version)
         ──► agent_runs (code_version = git commit, prompt_version, model_version)
         ──► game_prediction_outcomes (graded_at)
```

- Every pick must name the tool calls it came from (`trace_call_ids` is NOT NULL, **enforced** by the
  guardrail and by `json` and `traceable` above).
- Since 27 Nov 2026 the scheduled runs export `agent_runs` and `tool_calls`, so a pick stays traceable after
  CI rebuilds its database. Earlier picks cannot be traced (known gap above).
- **Gap**: nothing records which refresh produced which rows. `var/refresh.log` has one summary line per run
  and it is not committed. A recommended next step is an `ingest_runs` table (refresh id, step, source,
  rows added, started and finished, code version), with a `refresh_id` on each collected row.

## Schema changes

`contracts/schema.sql` was frozen after the Week 1 contract review. A change needs a pull request that
everyone reviews ([CONTRIBUTING.md](CONTRIBUTING.md)). The pull request must:

1. Change `contracts/schema.sql`. A column added to an existing table also gets an
   `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, so older databases pick it up on the next `init_schema`.
2. If the table is exported: update its column list in `data/collect.py` (`FILES`). `data/validate.py` reads
   the columns from there.
3. Add the column's rules to `data/validate.py` (`REQUIRED`, `ENUMS`, `RANGES`, `JSON_COLUMNS`) and a
   failing-row case to `tests/test_validate.py`.
4. Update the [catalog](#catalog) and, for a new source, the [source register](#sources).
5. Add an entry to `NOTES.md`, as with every push.

**Gap**: the schema has no version number, and the file still says "v0" although columns have been added
since. A recommended next step is a `schema_migrations` table (version, description, applied_at) written by
`init_schema`, so you can tell which changes a database has.

## Incidents

Data incidents go in [INCIDENTS.md](INCIDENTS.md), with the usual fields. Data incidents so far:

- **D-4**: upstream data lags, so played games are listed as unplayed.
- **D-5**: the interactive agent ran on a stale database and could not tell. This led to the freshness tool.
- **D-9**: the public app would have shown the owner's questions to visitors.
- **I-10**: the price feed disappears (induced).

A `data.validate` failure in a scheduled run means nothing was committed. Read the report in the run log,
fix the cause, and rerun the workflow by hand. Never edit `collected/` to make the check pass.

## NIST alignment

This section maps the rules in this document, and the controls already in the project, to two NIST
frameworks:

- the [AI Risk Management Framework (AI RMF 1.0)](https://airc.nist.gov/airmf-resources/airmf/5-sec-core/),
  because the project is a multi-agent AI system;
- the [Cybersecurity Framework (CSF) 2.0](https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf)
  (February 2024), whose Govern function covers policy, roles and supply chain.

Both frameworks are voluntary. The project is not certified against either, and the mapping shows coverage,
not compliance. The mapping stays at the level of categories (and the occasional subcategory that NIST's
text names directly), so it does not overclaim.

NIST has no finished standalone data governance framework. It is developing a
[Data Governance and Management (DGM) Profile](https://www.nist.gov/privacy-framework/new-projects/data-governance-and-management-profile)
that joins the Privacy Framework, the CSF and the AI RMF. Its initial public draft was not yet published
when this was written. Once it is, re-map this section to it.

**Status:**

- **covered**: a rule or control in the project addresses the category, and it is enforced or in force.
- **partial**: something exists, but there is a gap, named in the Next column.
- **gap**: nothing addresses it yet.

### AI RMF 1.0

| Category | What it asks (paraphrased) | In this project | Status | Next |
| --- | --- | --- | --- | --- |
| GOVERN 1 | Policies for mapping, measuring and managing AI risk are in place and transparent | This document; the rules in [CONTRIBUTING.md](CONTRIBUTING.md); the control audit (`agents/eval_controls.py`) separates enforced rules from described ones | covered | |
| GOVERN 2 | Accountability: roles and responsibilities are assigned | [Roles](#roles), by area A to D | partial | Put names against the roles |
| GOVERN 4 | A culture that considers and communicates AI risk | [INCIDENTS.md](INCIDENTS.md); "Known limits" in the README; the published negative result (the model is worse than the market) | covered | |
| GOVERN 6 | Policies for third-party software, data and supply chain risk | [Source register](#sources) and terms table; new sources need approval | partial | Resolve [decisions 1 and 2](#open-decisions) (Kalshi, Polymarket) |
| MAP 1 | The system's context is established | README: recommend-only, never places bets, class project, responsible-use section | covered | |
| MAP 2 | The system is categorized | Decision support with a market-anchored estimate (`MODEL_WEIGHT = 0.0`); data classes in the [catalog](#catalog) | covered | |
| MAP 3 | Capabilities, benefits and costs are compared with benchmarks | Every pick is stored beside the market baseline; the backtest against the closing line; cost per run recorded in `agent_runs` | covered | |
| MAP 4 | Risks mapped for every component, including third-party software and data (MAP 4.1: legal risks of components) | Source register and terms table; freshness of each source; known source quirks (INCIDENTS D-4) | partial | Finish the terms review for ESPN, CBS and Yahoo |
| MAP 5 | Impacts on people are characterized | Responsible-use section (betting is legal only in some states, staking cap, helpline) | partial | Note who might rely on the picks and how the app warns them |
| MEASURE 1 | Methods and metrics are chosen and applied | Hit rate, points, Brier scores, closing-line value; the [quality rules](#quality) | covered | |
| MEASURE 2 | The system is evaluated for trustworthy characteristics (MEASURE 2.8: transparency and accountability) | Decision log and `trace_call_ids`; the guardrail; code checks of every verdict and objection (`agents/analysis.py`); [docs/EVALUATION.md](EVALUATION.md) | covered | |
| MEASURE 3 | Risks are tracked over time | Freshness checks on every run; `data.validate` in CI and in every scheduled run; graded lessons each week | covered | |
| MEASURE 4 | Feedback on whether the measurement works | Control audit (rules broken one by one: did a test notice?); Monte Carlo audit of false lessons (`model/eval_lessons.py`) | covered | |
| MANAGE 1 | Identified risks are prioritized and responded to | [Open decisions](#open-decisions) with owners | partial | Decide and close decisions 1 to 4 |
| MANAGE 2 | Strategies limit negative impacts | Market anchoring; the stale-price confidence cap; a pick against the market needs grounded evidence; the confidence caps | covered | |
| MANAGE 3 | Third-party risks are managed (MANAGE 3.1: monitored regularly, with controls applied and documented) | The seasonal [review](#review) re-reads every provider's terms; ingest code skips unknown or invalid rows | partial | Run the first full review; close decisions 1 and 2 |
| MANAGE 4 | Response and recovery plans are documented and monitored | INCIDENTS.md; a failed check commits nothing and is rerun by hand ([Incidents](#incidents)); cold start from `deploy/history.duckdb.gz` | covered | |

Not mapped: GOVERN 3 (workforce diversity in AI risk work) and GOVERN 5 (engaging outside AI actors). They
concern how an organization runs, and a four-person class project does not address them.

### Generative AI Profile (NIST AI 600-1)

The [Generative AI Profile](https://www.nist.gov/itl/ai-risk-management-framework) (July 2024) lists risks
specific to generative AI. These are the ones that apply here:

| Risk | Where it shows up | Control |
| --- | --- | --- |
| Confabulation | An agent invents a number or a player (INCIDENTS D-13) | The guardrail; key players must be named in a retrieved document; numbers must match a tool call |
| Information integrity | A news item tries to flip every pick (prompt injection, INCIDENTS I-12) | Claims are checked in code; injected documents are flagged. A known weakness (the injection regex) is listed in EVALUATION.md |
| Intellectual property | Publisher headlines and summaries stored and shown | Store only what the feed publishes, with the link; [decision 3](#open-decisions) |
| Value chain and component integration | Third-party data and the model provider | Source register; processors table; decisions 1 and 2 |

### CSF 2.0

| Category | In this project | Status | Next |
| --- | --- | --- | --- |
| GV.OC Organizational Context | README: purpose, scope, private repo, course deadlines | covered | |
| GV.RR Roles, Responsibilities, and Authorities | [Roles](#roles) | partial | Names against the roles |
| GV.PO Policy | This document; CONTRIBUTING.md | covered | |
| GV.OV Oversight | Seasonal [review](#review) | partial | The first review is this version; repeat it next season |
| GV.SC Cybersecurity Supply Chain Risk Management (GV.SC-07: risks from suppliers and other third parties are understood and recorded) | Source register, terms table, processors table | partial | Decisions 1 and 2 |
| ID.AM Asset Management (ID.AM-07: inventories of data and their metadata are maintained) | [Catalog](#catalog) of every table, with origin, class, export and owner | covered | Keep it current (the [schema-change checklist](#schema-changes), step 4) |
| ID.RA Risk Assessment | Terms risks and open decisions; the edge searches and backtest | partial | A short risk list with likelihood and impact |
| ID.IM Improvement | INCIDENTS.md and NOTES.md feed fixes back into code and tests | covered | |
| PR.AA Identity Management, Authentication, and Access Control | Private repo; the passcode on live runs (constant-time check, limited attempts); repository secrets | partial | One shared passcode and no per-user accounts. Fine for a demo, not for wider use |
| PR.DS Data Security | Secrets git-ignored; integrity checks (`data.validate`, append-only); visitor replays isolated; synthetic data kept apart | covered | |
| PR.PS Platform Security | CI runs lint and tests on every push; Docker image; `requirements.txt` checked against `pyproject.toml` by a test | partial | Dependencies are ranges (`>=`), not pinned versions; consider a lock file |
| PR.IR Technology Infrastructure Resilience | `collected/` in git as the durable copy; the history snapshot; backup crons for late GitHub runs | partial | The hosted database loses runs on restart (no durable run store) |
| DE.CM Continuous Monitoring | Freshness checks; `data.validate` on every push and every scheduled run | covered | |
| DE.AE Adverse Event Analysis | The validator report in the workflow log | partial | Only GitHub's failed-run e-mail alerts anyone; consider a notification |
| RS.MA, RS.AN Incident Management and Analysis | INCIDENTS.md (induced and discovered entries, cause, fix) | covered | |
| RS.MI Incident Mitigation | A failed check commits nothing | covered | |
| RC.RP Incident Recovery Plan Execution | Cold start: restore the snapshot, import `collected/`, run the free refresh steps ([HOSTING.md](HOSTING.md)) | covered | |

Not mapped: RS.CO and RC.CO (incident reporting and recovery communication to outside parties). The
project has no outside users to notify.

### Other NIST resources to watch

- **[Privacy Framework](https://www.nist.gov/privacy-framework)**: of limited use here, because the project
  collects almost no personal data. The exception is free text typed into "Ask the agents" ([Retention](#retention)).
  Version 1.1 realigns it with CSF 2.0. Use 1.1 once it is final.
- **[SP 1800-39, Data Classification Practices](https://csrc.nist.gov/pubs/sp/1800/39/ipd)** (initial public
  draft, February 2026): compare its guidance with the classes in the [catalog](#catalog) when it is final.

## Open decisions

| # | Decision | Options | Owner | Status |
| --- | --- | --- | --- | --- |
| 1 | Kalshi data under the Developer Agreement (§3, §3.1, §4.1.1) | (a) ask Kalshi for written permission for a non-commercial class project; (b) use quotes live only: keep using them in runs but stop committing and displaying them; (c) drop Kalshi | B + steward | open |
| 2 | Polymarket data under the Terms §4.2 | (a) ask Polymarket; (b) treat it like Kalshi, option (b); (c) keep it, on the reading that the documented public API is permitted use | B + steward | open |
| 3 | News retention | Keep everything, or drop stories older than two seasons (bodies, or whole rows) | B + steward | open |
| 4 | `collected/` after the course | Archive privately, delete third-party data, or keep the repo as is | whole team | open |
| 5 | nflverse attribution | Add "Data: nflverse (CC BY 4.0)" to the README and the app footer | D | to do |
| 6 | Schema versioning and ingest log | Add `schema_migrations` and `ingest_runs` (see above) | B | proposed |
| 7 | Alerting on failed data checks | Rely on GitHub's failed-run e-mail, or add a notification (DE.AE) | D | proposed |
| 8 | Dependency pinning | Keep version ranges, or add a lock file for CI and the hosted app (PR.PS) | D | proposed |

## Review

Once per season, and whenever a source is added or its terms change, the data steward:

1. re-reads each provider's terms and updates the terms table;
2. runs `python -m data.validate` and `python -m model.evaluation audit`, and records the counts;
3. reviews the warnings, and either fixes each one or confirms it is still an accepted gap;
4. updates the [NIST alignment](#nist-alignment) status column;
5. updates the open decisions and the date below.

Last review: 29 Nov 2026 (first version).
