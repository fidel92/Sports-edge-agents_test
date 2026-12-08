# Data governance contribution

**Author:** Fidel (GitHub: fidel92)
**Course:** BUAN 6V99 Agentic AI, final project (Sports Edge Agents)
**Branch:** `data-governance` of `fidel92/Sports-edge-agents_test`, a fork of the team repository

This folder holds my individual contribution to the team project, gathered in one place for review. Everything in
it is my work. The rest of the repository is the team's.

## In one paragraph

The project already had strong data *integrity* controls: database constraints, synthetic-data separation, a
decision log that ties every pick to the tool calls behind it, and a freshness check. It had no data *governance*:
nothing recorded which sources the system depends on or on what terms, what each table holds, how long data is
kept, who may see it, or whether the data committed to `collected/` is valid. The prices, news archive, snapshots
and picks in `collected/` cannot be rebuilt if they are lost or corrupted. I added a governance document and an
automated data quality check that runs before anything is committed, so a bad export is never saved.

## What is in this folder

| Item | What it is |
| --- | --- |
| [`DATA_GOVERNANCE.md`](DATA_GOVERNANCE.md) | The governance document: roles, a register of the five data sources with their terms of use, a catalog of all 18 tables, access, retention, quality rules, lineage, a schema-change checklist, a NIST AI RMF 1.0 and CSF 2.0 crosswalk, and open decisions for the team |
| [`code/validate.py`](code/validate.py) | About 20 data quality checks on `collected/`: header, keys, types, required values, allowed values, ranges, game id format, JSON, cross-file references, traceability, no synthetic or demo rows, append-only |
| [`code/test_validate.py`](code/test_validate.py) | 32 tests: a clean data set passes, and each rule catches the one bad value it is meant for |
| [`changes-to-team-files/`](changes-to-team-files/) | My edits to five existing team files, as diffs (`+` lines are mine) |
| [`report/Data_Governance_Report.docx`](report/Data_Governance_Report.docx) | The written report: what existed, the gaps, what I added, results, NIST alignment, decisions needed |

The two code files are **copies for review**. The working versions live where the project runs them:
`data/validate.py` and `tests/test_validate.py`. The governance document also lives at `docs/DATA_GOVERNANCE.md`.

## My edits to existing team files

| File | Change |
| --- | --- |
| `.github/workflows/ci.yml` | Runs `python -m data.validate` on every push and pull request |
| `.github/workflows/refresh.yml` | Copies `collected/` before the export, validates the export against the copy, and commits only if it passes |
| `.github/workflows/weekly-picks.yml` | Same check; a dry run still uploads its output when the check fails, so it can be inspected |
| `README.md` | Links the governance document and adds the validate command |
| `docs/CONTRIBUTING.md` | A rule: a new data source needs a register entry, and the checks must pass |

## Results

| Check | Result |
| --- | --- |
| Data quality checks on the committed data (8 files, about 15,900 rows) | 0 errors; 2 warnings for a known gap (picks made before 27 Nov 2026 have no saved run) |
| Append-only check | Passes on unchanged data; fails, as it should, when a row is deleted |
| Tests | 32 passed |
| Lint (ruff) on the new code | Passed |
| Secrets scan of the branch | No API keys, tokens, `.env` or database files |

## Main findings for the team

1. **Terms of use.** Kalshi's Developer Agreement (§3, §3.1) limits API data to a member's own trading and bars
   storing or sharing it without written permission. Polymarket's Terms (§4.2) restrict scraping and
   redistribution. The project stores, commits and publicly displays both. This is listed as an open decision.
2. **Single source dependencies.** On 28 Nov 2026 the schedule source behind the nflverse library stopped
   answering, and every refresh failed. The team added a fallback afterwards. The governance document recommends
   source health checks for every source.
3. **Lineage.** 42 of 44 early predictions cannot be traced to their runs (fixed going forward on 27 Nov), and
   nothing records which refresh produced which rows. Recommended: an `ingest_runs` log and a `schema_migrations`
   table.

## How to run it

From the repository root, with the project installed (`pip install -e ".[dev]"`):

```bash
python -m data.validate                    # check collected/
python -m data.validate --json             # machine-readable report
pytest tests/test_validate.py -q           # the 32 tests
```

The whole change can be seen at
`https://github.com/fidel92/Sports-edge-agents_test/compare/main...data-governance`.
