"""llm_audit --logs grading boundaries."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cqc.tools import llm_audit

FULL = "█"
LIGHT = "░"


def write_logs(path: Path, records, extra_lines=()) -> str:
    lines = [json.dumps(r) for r in records] + list(extra_lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def calls(total: int, errors: int, cost: float = 0.01):
    return [
        {"model": "m", "status": "error" if i < errors else "ok", "retries": 0, "cost_usd": cost, "latency_ms": 10}
        for i in range(total)
    ]


def grade_of(text: str, label: str) -> str:
    line = next(l for l in text.splitlines() if l.startswith(label))
    return line[len(label.ljust(16)) + 2]


@pytest.mark.parametrize(
    "errors,expected",
    [
        (0, "A"), (1, "A"),      # 1% is still A
        (2, "B"), (3, "B"),      # 3% is still B
        (4, "C"), (7, "C"),      # 7% is still C
        (8, "D"), (15, "D"),     # 15% is still D
        (16, "F"), (100, "F"),
    ],
)
def test_reliability_boundaries(tmp_path, errors, expected):
    result = llm_audit.TOOL.call({"logs": write_logs(tmp_path / "l.jsonl", calls(100, errors))})
    assert result.exit_code == 0
    assert grade_of(result.text, "reliability") == expected


@pytest.mark.parametrize(
    "wasted,expected",
    [
        (0, "A"), (2, "A"),
        (3, "B"), (5, "B"),
        (6, "C"), (10, "C"),
        (11, "D"), (20, "D"),
        (21, "F"),
    ],
)
def test_spend_boundaries(tmp_path, wasted, expected):
    # 100 equally priced calls; `wasted` of them are retried (not errored) so reliability stays A.
    records = [
        {"status": "ok", "retries": 1 if i < wasted else 0, "cost_usd": 1.0} for i in range(100)
    ]
    result = llm_audit.TOOL.call({"logs": write_logs(tmp_path / "l.jsonl", records)})
    assert grade_of(result.text, "spend efficiency") == expected
    assert grade_of(result.text, "reliability") == "A"


def test_output_format_and_bars(tmp_path):
    result = llm_audit.TOOL.call({"logs": write_logs(tmp_path / "l.jsonl", calls(100, 5, 0.02))})
    lines = result.text.splitlines()
    assert lines[0] == "llm_audit: read-only, your logs"
    assert lines[1].startswith("spend efficiency  ")
    assert lines[2] == "reliability       C  " + FULL * 3 + LIGHT * 2
    assert lines[3] == "observability, governance, leverage: not graded from logs alone"
    assert len(lines) == 4


def test_errored_calls_count_toward_wasted_spend(tmp_path):
    records = calls(10, 2, cost=1.0)  # 20% of cost on errors, 20% error rate
    text = llm_audit.TOOL.call({"logs": write_logs(tmp_path / "l.jsonl", records)}).text
    assert grade_of(text, "spend efficiency") == "D"
    assert grade_of(text, "reliability") == "F"


def test_malformed_lines_are_skipped_and_counted(tmp_path):
    bad = ["not json", "[1, 2]", '{"status": "maybe"}', '{"retries": "x"}', '{"cost_usd": -1}']
    path = write_logs(tmp_path / "l.jsonl", calls(10, 0), extra_lines=bad)
    text = llm_audit.TOOL.call({"logs": path}).text
    assert text.splitlines()[-1] == "skipped 5 malformed lines"


def test_no_skipped_line_when_clean(tmp_path):
    text = llm_audit.TOOL.call({"logs": write_logs(tmp_path / "l.jsonl", calls(10, 0))}).text
    assert "skipped" not in text


def test_blank_lines_are_not_malformed(tmp_path):
    path = write_logs(tmp_path / "l.jsonl", calls(3, 0), extra_lines=["", "   "])
    assert "skipped" not in llm_audit.TOOL.call({"logs": path}).text


def test_missing_optional_keys_are_fine(tmp_path):
    path = write_logs(tmp_path / "l.jsonl", [{}, {"model": "x"}])
    result = llm_audit.TOOL.call({"logs": path})
    assert result.exit_code == 0
    assert grade_of(result.text, "reliability") == "A"


def test_no_cost_data_is_not_graded(tmp_path):
    path = write_logs(tmp_path / "l.jsonl", [{"status": "ok"}] * 5)
    text = llm_audit.TOOL.call({"logs": path}).text
    assert "spend efficiency  -  not graded: no cost_usd in logs" in text


def test_missing_file_is_an_error(tmp_path):
    result = llm_audit.TOOL.call({"logs": str(tmp_path / "nope.jsonl")})
    assert result.exit_code == 1
    assert "cannot read" in result.text


def test_empty_file_is_an_error(tmp_path):
    path = tmp_path / "e.jsonl"
    path.write_text("")
    assert llm_audit.TOOL.call({"logs": str(path)}).exit_code == 1


def test_neither_flag_is_exit_2():
    result = llm_audit.TOOL.call({})
    assert result.exit_code == 2


def test_both_flags_is_exit_2(tmp_path):
    assert llm_audit.TOOL.call({"sample": True, "logs": str(tmp_path / "x")}).exit_code == 2


def test_cli_logs_end_to_end(cqc, tmp_path):
    write_logs(tmp_path / "calls.jsonl", calls(100, 0))
    run = cqc("call", "llm_audit", "--logs", "calls.jsonl")
    assert run.code == 0
    assert run.out.splitlines()[0] == "llm_audit: read-only, your logs"
