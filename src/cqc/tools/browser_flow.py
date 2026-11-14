"""browser_flow: web automation, dry-run modes.

Validates a plan of browser steps and prints what it would do. This build
only plans: nothing is opened, clicked or typed, and `--execute` is refused.
"""

from __future__ import annotations

import json
import re
from typing import Any, List

from .base import JsonDict, Tool, ToolResult, usage_error

DESCRIPTION = "web automation, dry-run modes"

ACTIONS = ("open", "click", "type", "read")
STEP_KEYS = frozenset(("action", "target", "value", "writes"))
MAX_STEPS = 1000
MAX_PLAN_BYTES = 1024 * 1024
EXECUTE_REFUSAL = "execute mode is not part of this build; plans run as dry runs only"

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def validate_step(number: int, step: Any) -> List[str]:
    """Return the problems with one step (empty when it is valid)."""
    prefix = "step %d: " % number
    if not isinstance(step, dict):
        return [prefix + "must be an object"]
    problems = []
    for key in sorted(set(step) - STEP_KEYS):
        problems.append(prefix + "unknown key '%s'" % key)
    action = step.get("action")
    if action not in ACTIONS:
        problems.append(prefix + "action must be one of " + ", ".join(ACTIONS))
    target = step.get("target")
    if not isinstance(target, str) or not target.strip():
        problems.append(prefix + "target must be a non-empty string")
    elif _CONTROL_CHARS.search(target):
        problems.append(prefix + "target must not contain control characters")
    elif action == "open" and not target.startswith(("http://", "https://")):
        problems.append(prefix + "open target must start with http:// or https://")
    if "value" in step and not isinstance(step["value"], str):
        problems.append(prefix + "value must be a string")
    if action == "type" and not isinstance(step.get("value"), str):
        problems.append(prefix + "type needs a value")
    if "writes" in step and not isinstance(step["writes"], bool):
        problems.append(prefix + "writes must be true or false")
    return problems


def _load_plan(path: str) -> Any:
    """Read and parse the plan file; raises ValueError with a printable message."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_PLAN_BYTES + 1)
    except OSError as exc:
        raise ValueError("cannot read plan: %s" % (exc.strerror or exc))
    if len(raw) > MAX_PLAN_BYTES:
        raise ValueError("plan is larger than %d bytes" % MAX_PLAN_BYTES)
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("plan is not valid JSON")


def run(args: JsonDict) -> ToolResult:
    """Dry-run a plan for `--plan FILE.json`."""
    if args.get("execute"):
        return usage_error(EXECUTE_REFUSAL)
    path = args.get("plan")
    if not path:
        return usage_error("browser_flow: pass --plan FILE.json")
    try:
        plan = _load_plan(str(path))
    except ValueError as exc:
        return usage_error("browser_flow: %s" % exc)
    if not isinstance(plan, list) or not plan:
        return usage_error("browser_flow: plan must be a non-empty JSON list of steps")
    if len(plan) > MAX_STEPS:
        return usage_error("browser_flow: plan has more than %d steps" % MAX_STEPS)
    problems: List[str] = []
    for number, step in enumerate(plan, start=1):
        problems.extend(validate_step(number, step))
    if problems:
        return usage_error("\n".join(problems))
    lines: List[str] = []
    writes = 0
    for number, step in enumerate(plan, start=1):
        lines.append("%d. %s %s" % (number, step["action"], step["target"]))
        if step.get("writes") is True:
            writes += 1
            lines.append("   would write: %s" % step["target"])
    lines.append("dry run: %d steps, %d would write" % (len(plan), writes))
    return ToolResult("\n".join(lines))


TOOL = Tool(
    name="browser_flow",
    description=DESCRIPTION,
    properties={
        "plan": {"type": "string", "description": "JSON file: a list of browser steps"},
        "execute": {
            "type": "boolean",
            "description": "accepted but refused; plans run as dry runs only",
        },
    },
    run=run,
)
