"""data/validate.py: every rule fires on the bad row it is meant for, and the committed collected/ passes."""
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from data.collect import FILES
from data.validate import ERROR, WARNING, validate

NOW = datetime.fromisoformat("2026-11-29T12:00")  # naive UTC, as in the database
REPO_COLLECTED = Path(__file__).resolve().parent.parent / "collected"


def _good() -> dict[str, list[dict]]:
    """One valid, linked row per file: a run, its tool call, a prediction tracing to it, its analysis."""
    game = "2026_12_KC_BUF"
    return {
        "news.csv": [dict(doc_id="news:abc:KC", kind="news", team="KC", game_id=game,
                          published_at="2026-11-27 10:00:00", title="Chiefs news", body="[cbs] Chiefs news",
                          source_url="https://x.test/1", is_synthetic="false")],
        "odds_api.csv": [dict(odds_id="o1", game_id=game, book="draftkings", market="moneyline", side="home",
                              line="", price_american="-150", captured_at="2026-11-28 12:00:00",
                              is_closing="false", source="odds_api", is_synthetic="false")],
        "game_predictions.csv": [dict(
            prediction_id="p1", run_id="r1", game_id=game, season="2026", week="12",
            kickoff="2026-11-30 01:20:00", pick_side="home", pick_team="BUF", confidence="4",
            market_side="home", base_confidence="4", basis="books", market_home_p="0.6", book_home_p="0.6",
            exchange_home_p="", kalshi_home_p="", polymarket_home_p="", model_home_p="0.55", n_books="6",
            flags="[]", factors='["books"]', reasoning="market favourite", context_doc_ids="[]",
            trace_call_ids='["c1"]', source="agent", model_version="logreg_v3",
            created_at="2026-11-27 17:00:00", is_synthetic="false")],
        "game_analysis.csv": [dict(
            analysis_id="a1", prediction_id="p1", run_id="r1", game_id=game, season="2026", week="12",
            context_verdict='{"home_impact": "minor"}', objections="[]", skeptic_candidate="false",
            candidate_reasons="", skeptic_consulted="false", created_at="2026-11-27 17:00:00",
            is_synthetic="false", move_backing="none")],
        "exchange_quotes.csv": [dict(quote_id="q1", game_id=game, venue="kalshi", side="home", bid="0.58",
                                     ask="0.60", last="0.59", volume="1000", liquidity="",
                                     market_ref="KXNFLGAME-X", captured_at="2026-11-28 12:00:00",
                                     is_synthetic="false")],
        "slate_snapshots.csv": [dict(snapshot_at="2026-11-28 12:00:00", game_id=game, side="home",
                                     season="2026", week="12", kickoff="2026-11-30 01:20:00",
                                     model_version="logreg_v3", book="draftkings", price_american="-150",
                                     fair_p="0.58", model_p="0.55", gap="-0.03", assessment="agrees",
                                     estimate_p="0.58", ev="0.01", ev_if_model_right="-0.02",
                                     is_synthetic="false")],
        "agent_runs.csv": [dict(run_id="r1", started_at="2026-11-27 16:58:00", finished_at="2026-11-27 17:00:00",
                                question="Pick week 12", plan="", model_version="logreg_v3",
                                prompt_version="v0", code_version="abc123", demo_mode="false", status="ok",
                                final_answer="{}", input_tokens="100", output_tokens="50",
                                total_cost_usd="0.5", model_usage="", is_synthetic="false")],
        "tool_calls.csv": [dict(call_id="c1", run_id="r1", agent="orchestrator", tool="predict_slate",
                                args="{}", result='"{}"', result_source="live", latency_ms="12", error="",
                                called_at="2026-11-27 16:59:00")],
    }


def _write(directory: Path, rows: dict[str, list[dict]]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, (_t, _w, _k, columns) in FILES.items():
        pd.DataFrame(rows[name], columns=list(columns)).to_csv(directory / name, index=False)
    return directory


def _rules(report, severity=ERROR) -> set[tuple[str, str]]:
    return {(i.file, i.rule) for i in report.issues if i.severity == severity}


def _broken(tmp_path, name, **changes):
    rows = _good()
    rows[name][0].update(changes)
    return validate(_write(tmp_path / "c", rows), now=NOW)


def test_good_rows_pass_with_no_issues(tmp_path):
    report = validate(_write(tmp_path / "c", _good()), now=NOW)
    assert report.ok and report.issues == []


def test_fixture_covers_every_exported_file():
    assert set(_good()) == set(FILES)
    for name, (_t, _w, _k, columns) in FILES.items():
        assert set(_good()[name][0]) == set(columns), name


@pytest.mark.parametrize("name, changes, rule", [
    ("odds_api.csv", dict(price_american="50"), "american_price"),
    ("odds_api.csv", dict(market="parlay"), "allowed_values"),
    ("odds_api.csv", dict(line="-3.5"), "line_matches_market"),
    ("odds_api.csv", dict(game_id="KC at BUF"), "game_id_format"),
    ("odds_api.csv", dict(captured_at="2027-01-01 00:00:00"), "not_future"),
    ("odds_api.csv", dict(captured_at="yesterday"), "type"),
    ("odds_api.csv", dict(is_synthetic="true"), "no_synthetic"),
    ("odds_api.csv", dict(odds_id=""), "key_not_null"),
    ("exchange_quotes.csv", dict(bid="1.5"), "range"),
    ("exchange_quotes.csv", dict(venue="betfair"), "allowed_values"),
    ("game_predictions.csv", dict(confidence="11"), "range"),
    ("game_predictions.csv", dict(market_home_p="0"), "range"),
    ("game_predictions.csv", dict(week="13"), "game_id_matches_week"),
    ("game_predictions.csv", dict(pick_team="KC"), "pick_team_matches_side"),
    ("game_predictions.csv", dict(trace_call_ids="[]"), "json"),
    ("game_predictions.csv", dict(factors="{not json"), "json"),
    ("game_predictions.csv", dict(reasoning=""), "required"),
    ("game_predictions.csv", dict(trace_call_ids='["c_missing"]'), "traceable"),
    ("agent_runs.csv", dict(demo_mode="true"), "no_demo_runs"),
    ("agent_runs.csv", dict(status="done"), "allowed_values"),
    ("tool_calls.csv", dict(run_id="r_missing"), "reference"),
    ("game_analysis.csv", dict(prediction_id="p_missing"), "reference"),
    ("slate_snapshots.csv", dict(fair_p="1.2"), "range"),
    ("news.csv", dict(kind="tweet"), "allowed_values"),
])
def test_each_rule_catches_its_bad_row(tmp_path, name, changes, rule):
    report = _broken(tmp_path, name, **changes)
    assert not report.ok
    assert (name, rule) in _rules(report)


def test_duplicate_keys_fail(tmp_path):
    rows = _good()
    rows["odds_api.csv"].append(dict(rows["odds_api.csv"][0]))
    report = validate(_write(tmp_path / "c", rows), now=NOW)
    assert ("odds_api.csv", "key_unique") in _rules(report)


def test_a_wrong_header_fails_and_stops_that_files_checks(tmp_path):
    d = _write(tmp_path / "c", _good())
    pd.read_csv(d / "news.csv").drop(columns=["body"]).to_csv(d / "news.csv", index=False)
    report = validate(d, now=NOW)
    assert [i.rule for i in report.issues if i.file == "news.csv"] == ["columns"]


def test_known_gaps_are_warnings_not_errors(tmp_path):
    # A pick whose run was never saved (before 27 Nov 2026): reported, but the run still passes.
    rows = _good()
    rows["game_predictions.csv"][0]["run_id"] = "old_run"
    rows["game_analysis.csv"][0]["run_id"] = "old_run"
    rows["exchange_quotes.csv"][0].update(bid="0.7", ask="0.6")
    rows["game_predictions.csv"][0]["created_at"] = "2026-11-30 02:00:00"
    report = validate(_write(tmp_path / "c", rows), now=datetime.fromisoformat("2026-12-01T00:00"))
    assert report.ok
    assert {("game_predictions.csv", "reference"), ("game_analysis.csv", "reference"),
            ("exchange_quotes.csv", "bid_below_ask"),
            ("game_predictions.csv", "pick_before_kickoff")} <= _rules(report, WARNING)


def test_a_missing_file_is_a_warning(tmp_path):
    d = _write(tmp_path / "c", _good())
    (d / "news.csv").unlink()
    report = validate(d, now=NOW)
    assert report.ok and ("news.csv", "file_present") in _rules(report, WARNING)


def test_append_only_catches_a_deleted_row(tmp_path):
    before = _good()
    before["odds_api.csv"].append(dict(before["odds_api.csv"][0], odds_id="o0"))
    baseline = _write(tmp_path / "before", before)
    current = _write(tmp_path / "after", _good())  # o0 is gone
    report = validate(current, baseline=baseline, now=NOW)
    assert ("odds_api.csv", "append_only") in _rules(report)
    assert validate(baseline, baseline=baseline, now=NOW).ok  # nothing deleted: passes


def test_the_committed_collected_data_passes():
    if not (REPO_COLLECTED / "odds_api.csv").exists():
        pytest.skip("no collected/ in this checkout")
    report = validate(REPO_COLLECTED)
    assert report.ok, [(i.file, i.rule, i.message, i.examples) for i in report.errors]
