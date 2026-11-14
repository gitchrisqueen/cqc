"""llm_audit: grade an LLM stack, A to F.

Read-only. `--sample` prints a fixed example report. `--logs FILE.jsonl`
grades two areas (reliability and spend efficiency) from real call logs and
says plainly that the other three are not graded from logs alone.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Sequence, Tuple

from .base import JsonDict, Tool, ToolResult, fail, usage_error

DESCRIPTION = "grade an LLM stack, A to F"

LABEL_WIDTH = 16
BAR_WIDTH = 5
FILLED = {"A": 5, "B": 4, "C": 3, "D": 2, "F": 1}

SAMPLE_GRADES: Sequence[Tuple[str, str]] = (
    ("spend efficiency", "B"),
    ("reliability", "C"),
    ("observability", "B"),
    ("governance", "C"),
    ("leverage", "A"),
)

# (grade, upper limit in percent), checked in order; anything above is F.
RELIABILITY_LIMITS: Sequence[Tuple[str, int]] = (("A", 1), ("B", 3), ("C", 7), ("D", 15))
SPEND_LIMITS: Sequence[Tuple[str, int]] = (("A", 2), ("B", 5), ("C", 10), ("D", 20))

_BAD_LINE = (ValueError, OverflowError, RecursionError)


def bar(grade: str) -> str:
    """Five-character bar: filled blocks for the grade, light blocks for the rest."""
    filled = FILLED[grade]
    return "█" * filled + "░" * (BAR_WIDTH - filled)


def row(label: str, grade: str) -> str:
    """One report row: label, grade letter, bar."""
    return "%s  %s  %s" % (label.ljust(LABEL_WIDTH), grade, bar(grade))


def grade_share(bad: float, total: float, limits: Sequence[Tuple[str, int]]) -> str:
    """Grade the share bad/total against percent limits (inclusive upper bounds)."""
    for grade, percent in limits:
        if bad * 100 <= percent * total:
            return grade
    return "F"


@dataclass
class LogStats:
    """Totals read from a JSON-lines call log."""

    calls: int = 0
    errors: int = 0
    cost: float = 0.0
    wasted_cost: float = 0.0
    skipped: int = 0


def _number(value: Any) -> float:
    """A finite, non-negative number; 0.0 when absent. Raises ValueError otherwise."""
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("not a number")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError("out of range")
    return number


def _parse_line(raw: bytes) -> Tuple[bool, bool, float]:
    """Parse one log line into (errored, retried, cost). Raises on a malformed line."""
    record = json.loads(raw.decode("utf-8"))
    if not isinstance(record, dict):
        raise ValueError("not an object")
    model = record.get("model")
    if model is not None and not isinstance(model, str):
        raise ValueError("bad model")
    status = record.get("status")
    if status not in (None, "ok", "error"):
        raise ValueError("bad status")
    retries = record.get("retries")
    if retries is not None and (
        isinstance(retries, bool) or not isinstance(retries, int) or retries < 0
    ):
        raise ValueError("bad retries")
    cost = _number(record.get("cost_usd"))
    _number(record.get("latency_ms"))
    return status == "error", bool(retries), cost


def read_logs(path: str) -> LogStats:
    """Read a JSON-lines file; malformed lines are counted, not fatal."""
    stats = LogStats()
    with open(path, "rb") as handle:
        for raw in handle:
            if not raw.strip():
                continue
            try:
                errored, retried, cost = _parse_line(raw)
            except _BAD_LINE:
                stats.skipped += 1
                continue
            stats.calls += 1
            stats.cost += cost
            if errored:
                stats.errors += 1
            if errored or retried:
                stats.wasted_cost += cost
    return stats


def _report_logs(path: str) -> ToolResult:
    try:
        stats = read_logs(path)
    except OSError as exc:
        return fail("llm_audit: cannot read %s: %s" % (path, exc.strerror or exc))
    if stats.calls == 0:
        extra = " (%d malformed)" % stats.skipped if stats.skipped else ""
        return fail("llm_audit: no valid log lines in %s%s" % (path, extra))
    lines = ["llm_audit: read-only, your logs"]
    if stats.cost > 0:
        spend = grade_share(stats.wasted_cost, stats.cost, SPEND_LIMITS)
        lines.append(row("spend efficiency", spend))
    else:
        lines.append("%s  -  not graded: no cost_usd in logs" % "spend efficiency".ljust(LABEL_WIDTH))
    lines.append(row("reliability", grade_share(stats.errors, stats.calls, RELIABILITY_LIMITS)))
    lines.append("observability, governance, leverage: not graded from logs alone")
    if stats.skipped:
        lines.append("skipped %d malformed lines" % stats.skipped)
    return ToolResult("\n".join(lines))


def run(args: JsonDict) -> ToolResult:
    """Run the audit for `--sample` or `--logs FILE`."""
    sample = bool(args.get("sample"))
    logs = args.get("logs")
    if sample and logs:
        return usage_error("llm_audit: pass --sample or --logs FILE.jsonl, not both")
    if not sample and not logs:
        return usage_error("llm_audit: pass --sample or --logs FILE.jsonl")
    if sample:
        lines = ["llm_audit: read-only, sample data"]
        lines.extend(row(label, grade) for label, grade in SAMPLE_GRADES)
        lines.append("next: put a real check behind the model")
        return ToolResult("\n".join(lines))
    return _report_logs(str(logs))


TOOL = Tool(
    name="llm_audit",
    description=DESCRIPTION,
    properties={
        "sample": {"type": "boolean", "description": "print a fixed example report"},
        "logs": {
            "type": "string",
            "description": "JSON-lines call log (model, status, retries, cost_usd, latency_ms)",
        },
    },
    run=run,
)
