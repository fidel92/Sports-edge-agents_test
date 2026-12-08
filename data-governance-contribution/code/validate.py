"""Data quality checks for `collected/`, the data that cannot be rebuilt. Plain code, no model, no database.

`collected/` is the only copy of the news archive, the live sportsbook and exchange prices, the pre-kickoff
snapshots, the weekly picks and the decision log behind them (see data/collect.py). Every machine and the hosted
app import it, so a bad export spreads everywhere. These checks read the CSV files directly, so they run before
anything is committed (the scheduled workflows) and on every push (CI).

Errors fail the run. Warnings are reported but allowed: they are known, accepted gaps (for example the picks
made before 27 Nov 2026, whose runs were never saved). Every rule is listed in docs/DATA_GOVERNANCE.md, and a
rule added here should be added there.

The column lists and SQL types come from data/collect.py (`FILES`), so a column added to the export is checked
with no change here.

Run:  python -m data.validate                          check collected/
      python -m data.validate --baseline /tmp/before   also check that no row was deleted (append-only)
      python -m data.validate --json                   machine-readable report
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from data.collect import COLLECTED_DIR, FILES

ERROR, WARNING = "error", "warning"

GAME_ID = re.compile(r"^\d{4}_\d{2}_[A-Z]{2,3}_[A-Z]{2,3}$")  # contracts/types.make_game_id
TRUE, FALSE = "true", "false"
FUTURE_TOLERANCE = timedelta(days=1)  # a capture time later than this past "now" is a clock or parsing bug
MAX_EXAMPLES = 5

# Columns that must be present on every row (keys are always required). From the NOT NULL columns in
# contracts/schema.sql that the export carries.
REQUIRED = {
    "news.csv": ["kind", "body"],
    "odds_api.csv": ["game_id", "book", "market", "side", "price_american", "captured_at", "source"],
    "game_predictions.csv": ["run_id", "game_id", "season", "week", "pick_side", "pick_team", "confidence",
                             "market_side", "base_confidence", "basis", "market_home_p", "n_books",
                             "reasoning", "trace_call_ids", "source", "model_version", "created_at"],
    "game_analysis.csv": ["prediction_id", "run_id", "game_id", "season", "week", "skeptic_candidate",
                          "skeptic_consulted", "created_at"],
    "exchange_quotes.csv": ["game_id", "venue", "side", "captured_at"],
    "slate_snapshots.csv": ["season", "week", "kickoff", "model_version", "book", "price_american", "fair_p",
                            "model_p", "gap", "assessment", "estimate_p", "ev", "ev_if_model_right"],
    "agent_runs.csv": ["started_at", "question", "demo_mode", "status"],
    "tool_calls.csv": ["run_id", "agent", "tool", "called_at"],
}

# Allowed values (from the CHECK constraints in contracts/schema.sql and contracts/types.py). Empty is allowed
# only where the column is not in REQUIRED.
ENUMS = {
    "news.csv": {"kind": {"news"}},
    "odds_api.csv": {"market": {"moneyline", "spread", "total"},
                     "side": {"home", "away", "over", "under"}, "source": {"odds_api"}},
    "game_predictions.csv": {"pick_side": {"home", "away"}, "market_side": {"home", "away"},
                             "basis": {"books", "exchange", "model"}, "source": {"agent", "baseline"}},
    "exchange_quotes.csv": {"venue": {"kalshi", "polymarket"}, "side": {"home", "away"}},
    "slate_snapshots.csv": {"side": {"home", "away"}},
    "agent_runs.csv": {"status": {"running", "ok", "error", "rejected"}},
    "tool_calls.csv": {"result_source": {"live", "cache", "fixture", "replay", "computed"}},
}

# (low, high, inclusive) for numeric columns; empty values are skipped here (REQUIRED covers presence).
RANGES = {
    "game_predictions.csv": {
        "confidence": (1, 10, True), "base_confidence": (1, 10, True), "n_books": (0, 100, True),
        "market_home_p": (0, 1, False), "book_home_p": (0, 1, False), "exchange_home_p": (0, 1, True),
        "kalshi_home_p": (0, 1, True), "polymarket_home_p": (0, 1, True), "model_home_p": (0, 1, False),
    },
    "exchange_quotes.csv": {"bid": (0, 1, True), "ask": (0, 1, True), "last": (0, 1, True),
                            "volume": (0, None, True), "liquidity": (0, None, True)},
    "slate_snapshots.csv": {"fair_p": (0, 1, False), "model_p": (0, 1, False), "estimate_p": (0, 1, False)},
    "agent_runs.csv": {"input_tokens": (0, None, True), "output_tokens": (0, None, True),
                       "total_cost_usd": (0, None, True)},
    "tool_calls.csv": {"latency_ms": (0, None, True)},
}
SEASON_WEEK = {"season": (2000, 2100, True), "week": (1, 22, True)}

# Times at which we observed or wrote something; none can be in the future. (kickoff can.)
CAPTURE_COLUMNS = {"captured_at", "snapshot_at", "created_at", "published_at", "called_at", "started_at",
                   "finished_at"}

# Columns holding JSON text, and whether the value must be a non-empty list.
JSON_COLUMNS = {
    "game_predictions.csv": {"flags": False, "factors": False, "context_doc_ids": False,
                             "trace_call_ids": True},
    "game_analysis.csv": {"context_verdict": False, "objections": False},
    "agent_runs.csv": {"plan": False},
    "tool_calls.csv": {"args": False},
}

# child file, child column, parent file, parent column, severity, why the severity
REFERENCES = [
    ("tool_calls.csv", "run_id", "agent_runs.csv", "run_id", ERROR,
     "a tool call is exported only with its run"),
    ("game_analysis.csv", "prediction_id", "game_predictions.csv", "prediction_id", ERROR,
     "an analysis belongs to a stored prediction"),
    ("game_predictions.csv", "run_id", "agent_runs.csv", "run_id", WARNING,
     "picks made before 27 Nov 2026 have no saved run (known gap)"),
    ("game_analysis.csv", "run_id", "agent_runs.csv", "run_id", WARNING,
     "analyses made before 27 Nov 2026 have no saved run (known gap)"),
]


@dataclass
class Issue:
    file: str
    rule: str
    severity: str
    message: str
    count: int = 0
    examples: list[str] = field(default_factory=list)


@dataclass
class Report:
    directory: str
    rows: dict[str, int]
    issues: list[Issue]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == WARNING]

    @property
    def ok(self) -> bool:
        return not self.errors


def _examples(values: Iterable) -> list[str]:
    out: list[str] = []
    for v in values:
        text = str(v)[:80]
        if text in out:
            continue
        out.append(text)
        if len(out) == MAX_EXAMPLES:
            break
    return out


def _flag(issues: list[Issue], name: str, rule: str, severity: str, message: str, bad: pd.Series,
          shown: pd.Series | None = None) -> None:
    """Add an issue when the boolean mask `bad` has any True; examples come from `shown` (default: the index)."""
    n = int(bad.sum())
    if n:
        values = (shown if shown is not None else bad.index.to_series())[bad]
        issues.append(Issue(name, rule, severity, message, n, _examples(values)))


def _key(df: pd.DataFrame, keys: list[str]) -> pd.Series:
    return df[keys].astype(str).agg("|".join, axis=1) if len(keys) > 1 else df[keys[0]]


def read(path: Path) -> pd.DataFrame:
    """Every value as text; an empty field (DuckDB's NULL) stays an empty string."""
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _parse_time(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.where(s != ""), errors="coerce", format="mixed")


def check_file(name: str, df: pd.DataFrame, now: datetime) -> list[Issue]:
    """Checks that need only this file."""
    _table, _where, keys, columns = FILES[name]
    issues: list[Issue] = []

    # Header: exactly the exported columns, in order (data.collect writes and reads them by name and type).
    if list(df.columns) != list(columns):
        missing = [c for c in columns if c not in df.columns]
        extra = [c for c in df.columns if c not in columns]
        issues.append(Issue(name, "columns", ERROR,
                            f"header does not match data/collect.py: missing {missing}, extra {extra}"
                            + ("" if missing or extra else ", wrong order")))
        if missing:
            return issues  # the remaining checks assume the columns exist
    if df.empty:
        return issues

    # Keys: present and unique (import_all skips a duplicate key, so a second row would be silently lost).
    key = _key(df, keys)
    _flag(issues, name, "key_not_null", ERROR, f"empty key ({', '.join(keys)})",
          (df[keys] == "").any(axis=1), key)
    _flag(issues, name, "key_unique", ERROR, f"duplicate key ({', '.join(keys)})", key.duplicated(keep=False), key)

    # Required values.
    for col in REQUIRED.get(name, []):
        _flag(issues, name, "required", ERROR, f"{col} is empty", df[col] == "", key)

    # Types, from the SQL types the import uses.
    for col, sql in columns.items():
        s = df[col]
        present = s != ""
        if sql == "BOOLEAN":
            _flag(issues, name, "type", ERROR, f"{col} is not true/false",
                  present & ~s.str.lower().isin([TRUE, FALSE]), s)
        elif sql == "INTEGER":
            _flag(issues, name, "type", ERROR, f"{col} is not a whole number",
                  present & ~s.str.fullmatch(r"-?\d+"), s)
        elif sql == "DOUBLE":
            _flag(issues, name, "type", ERROR, f"{col} is not a number",
                  present & pd.to_numeric(s, errors="coerce").isna(), s)
        elif sql == "TIMESTAMP":
            parsed = _parse_time(s)
            _flag(issues, name, "type", ERROR, f"{col} is not a timestamp", present & parsed.isna(), s)
            if col in CAPTURE_COLUMNS:
                _flag(issues, name, "not_future", ERROR, f"{col} is in the future (times are naive UTC)",
                      parsed > pd.Timestamp(now + FUTURE_TOLERANCE), s)

    # No synthetic rows: the export filters them, so one here means the filter broke.
    if "is_synthetic" in df.columns:
        _flag(issues, name, "no_synthetic", ERROR, "synthetic row in collected data",
              df["is_synthetic"].str.lower() == TRUE, key)
    if name == "agent_runs.csv":
        _flag(issues, name, "no_demo_runs", ERROR, "demo-mode run in collected data",
              df["demo_mode"].str.lower() == TRUE, key)

    # Canonical game ids, and season/week that agree with the id.
    if "game_id" in df.columns:
        gid = df["game_id"]
        _flag(issues, name, "game_id_format", ERROR, "game_id is not '<season>_<week 2-digit>_<AWAY>_<HOME>'",
              (gid != "") & ~gid.str.match(GAME_ID), gid)
        if {"season", "week"} <= set(df.columns):
            ok = gid.str.match(GAME_ID)
            expect = df["season"] + "_" + df["week"].str.zfill(2)
            _flag(issues, name, "game_id_matches_week", ERROR, "season/week differ from the game_id",
                  ok & (gid.str[:7] != expect), gid)

    # Allowed values.
    for col, allowed in ENUMS.get(name, {}).items():
        s = df[col]
        _flag(issues, name, "allowed_values", ERROR, f"{col} not in {sorted(allowed)}",
              (s != "") & ~s.isin(allowed), s)

    # Ranges.
    ranges = {**(SEASON_WEEK if "season" in df.columns else {}), **RANGES.get(name, {})}
    for col, (low, high, inclusive) in ranges.items():
        x = pd.to_numeric(df[col], errors="coerce")
        bad = pd.Series(False, index=df.index)
        if low is not None:
            bad |= (x < low) if inclusive else (x <= low)
        if high is not None:
            bad |= (x > high) if inclusive else (x >= high)
        bounds = f"{'[' if inclusive else '('}{low}, {high if high is not None else 'inf'}{']' if inclusive else ')'}"
        _flag(issues, name, "range", ERROR, f"{col} outside {bounds}", bad & x.notna(), df[col])

    # American prices are never between -100 and +100 (schema CHECK on odds and slate_snapshots).
    if "price_american" in df.columns:
        p = pd.to_numeric(df["price_american"], errors="coerce")
        _flag(issues, name, "american_price", ERROR, "price_american between -100 and +100",
              p.notna() & (p > -100) & (p < 100), df["price_american"])

    # A moneyline quote has no line; a spread or total quote has one.
    if name == "odds_api.csv":
        ml = df["market"] == "moneyline"
        _flag(issues, name, "line_matches_market", ERROR, "moneyline row with a line, or spread/total without",
              (ml & (df["line"] != "")) | (~ml & (df["line"] == "")), key)

    # An exchange quote whose bid is above its ask is a crossed book: a feed or parsing problem.
    if name == "exchange_quotes.csv":
        bid, ask = pd.to_numeric(df["bid"], errors="coerce"), pd.to_numeric(df["ask"], errors="coerce")
        _flag(issues, name, "bid_below_ask", WARNING, "bid above ask (crossed book)", bid > ask, key)

    # Picks are made before kickoff; grading ignores any row made after it.
    if name == "game_predictions.csv":
        created, kickoff = _parse_time(df["created_at"]), _parse_time(df["kickoff"])
        _flag(issues, name, "pick_before_kickoff", WARNING, "prediction stored after kickoff (not graded)",
              kickoff.notna() & (created >= kickoff), key)
        team = df["pick_team"]
        side_team = df["game_id"].str.split("_").str[3].where(df["pick_side"] == "home",
                                                               df["game_id"].str.split("_").str[2])
        _flag(issues, name, "pick_team_matches_side", ERROR, "pick_team is not the team on pick_side",
              df["game_id"].str.match(GAME_ID) & (team != side_team), key)

    # JSON text parses; trace_call_ids is a non-empty list (every pick traces to tool calls).
    for col, nonempty_list in JSON_COLUMNS.get(name, {}).items():
        bad = []
        for i, v in df[col].items():
            if v == "":
                continue
            try:
                value = json.loads(v)
            except ValueError:
                bad.append(i)
                continue
            if nonempty_list and not (isinstance(value, list) and value):
                bad.append(i)
        mask = df.index.isin(bad)
        what = "is not a non-empty JSON list" if nonempty_list else "is not valid JSON"
        _flag(issues, name, "json", ERROR, f"{col} {what}", pd.Series(mask, index=df.index), key)
    return issues


def check_references(frames: dict[str, pd.DataFrame]) -> list[Issue]:
    """Rows that point at a row in another file. There are no foreign keys (schema.sql), so this is the check."""
    issues: list[Issue] = []
    for child, ccol, parent, pcol, severity, why in REFERENCES:
        if child not in frames or parent not in frames:
            continue
        c, p = frames[child], frames[parent]
        if ccol not in c.columns or pcol not in p.columns:
            continue
        _flag(issues, child, "reference", severity, f"{ccol} not found in {parent} ({why})",
              (c[ccol] != "") & ~c[ccol].isin(set(p[pcol])), c[ccol])

    # A prediction whose run was saved must trace to tool calls of that run that were saved too.
    preds, calls, runs = (frames.get(n) for n in ("game_predictions.csv", "tool_calls.csv", "agent_runs.csv"))
    if preds is not None and calls is not None and runs is not None and not preds.empty:
        known = set(calls["call_id"])
        saved = preds["run_id"].isin(set(runs["run_id"]))
        missing = pd.Series(False, index=preds.index)
        for i, v in preds.loc[saved, "trace_call_ids"].items():
            try:
                ids = json.loads(v) if v else []
            except ValueError:
                continue  # reported by the json rule
            missing[i] = isinstance(ids, list) and any(str(x) not in known for x in ids)
        _flag(issues, "game_predictions.csv", "traceable", ERROR,
              "trace_call_ids names a tool call missing from tool_calls.csv although its run was saved",
              missing, preds["prediction_id"])
    return issues


def check_append_only(frames: dict[str, pd.DataFrame], baseline: Path) -> list[Issue]:
    """collected/ only grows: every key in the baseline copy must still be there."""
    issues: list[Issue] = []
    for name, (_t, _w, keys, _c) in FILES.items():
        before_path = baseline / name
        if not before_path.exists() or name not in frames:
            continue
        before = read(before_path)
        if before.empty or not set(keys) <= set(before.columns) or not set(keys) <= set(frames[name].columns):
            continue
        now_keys = set(_key(frames[name], keys))
        old = _key(before, keys)
        _flag(issues, name, "append_only", ERROR, "row deleted since the baseline", ~old.isin(now_keys), old)
    return issues


def validate(directory: Path = COLLECTED_DIR, baseline: Path | None = None,
             now: datetime | None = None) -> Report:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    frames: dict[str, pd.DataFrame] = {}
    issues: list[Issue] = []
    for name in FILES:
        path = directory / name
        if not path.exists():
            # A fresh checkout may lack a file that nothing has exported yet; that is not bad data.
            issues.append(Issue(name, "file_present", WARNING, "file missing"))
            continue
        try:
            frames[name] = read(path)
        except (pd.errors.ParserError, UnicodeDecodeError) as exc:
            issues.append(Issue(name, "readable", ERROR, f"cannot be read as CSV: {exc}"))
            continue
        issues += check_file(name, frames[name], now)
    issues += check_references(frames)
    if baseline is not None:
        issues += check_append_only(frames, baseline)
    return Report(str(directory), {n: len(f) for n, f in frames.items()}, issues)


def print_report(report: Report) -> None:
    total = sum(report.rows.values())
    print(f"VALIDATE {report.directory}: {len(report.rows)} files, {total:,} rows")
    for name, n in report.rows.items():
        print(f"  {name:<22} {n:>8,} rows")
    for issue in report.errors + report.warnings:
        count = f" ({issue.count:,} rows)" if issue.count else ""
        print(f"{issue.severity.upper():<8} {issue.file}: [{issue.rule}] {issue.message}{count}")
        if issue.examples:
            print(f"         e.g. {', '.join(issue.examples)}")
    verdict = "OK" if report.ok else "FAILED"
    print(f"{verdict}: {len(report.errors)} errors, {len(report.warnings)} warnings")


def main() -> None:
    ap = argparse.ArgumentParser(description="Data quality checks for collected/")
    ap.add_argument("--dir", default=str(COLLECTED_DIR))
    ap.add_argument("--baseline", default=None, help="an earlier copy of collected/; no row may be missing")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    report = validate(Path(args.dir), Path(args.baseline) if args.baseline else None)
    if args.json:
        print(json.dumps({"directory": report.directory, "rows": report.rows, "ok": report.ok,
                          "issues": [asdict(i) for i in report.issues]}, indent=2))
    else:
        print_report(report)
    sys.exit(0 if report.ok else 1)


if __name__ == "__main__":
    main()
