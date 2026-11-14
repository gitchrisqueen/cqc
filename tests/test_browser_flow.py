"""browser_flow: dry-run plans only."""

from __future__ import annotations

import json
from pathlib import Path

from cqc.tools import browser_flow


def plan_file(tmp_path: Path, plan) -> str:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    return str(path)


def test_dry_run_output(tmp_path):
    plan = [
        {"action": "open", "target": "https://example.com"},
        {"action": "type", "target": "#email", "value": "a@example.com", "writes": True},
        {"action": "click", "target": "button.submit", "writes": True},
        {"action": "read", "target": "h1", "writes": False},
    ]
    result = browser_flow.TOOL.call({"plan": plan_file(tmp_path, plan)})
    assert result.exit_code == 0
    assert result.text == (
        "1. open https://example.com\n"
        "2. type #email\n"
        "   would write: #email\n"
        "3. click button.submit\n"
        "   would write: button.submit\n"
        "4. read h1\n"
        "dry run: 4 steps, 2 would write"
    )


def test_execute_is_refused_with_exit_2(tmp_path):
    result = browser_flow.TOOL.call({"plan": plan_file(tmp_path, []), "execute": True})
    assert result.exit_code == 2
    assert result.text == "execute mode is not part of this build; plans run as dry runs only"


def test_execute_refused_through_the_cli(cqc, tmp_path):
    run = cqc("call", "browser_flow", "--plan", plan_file(tmp_path, [{"action": "read", "target": "h1"}]), "--execute")
    assert run.code == 2
    assert run.out == "execute mode is not part of this build; plans run as dry runs only\n"


def test_invalid_steps_name_the_step_number(tmp_path):
    plan = [
        {"action": "open", "target": "https://example.com"},
        {"action": "explode", "target": "x"},
        {"action": "click"},
        "not an object",
        {"action": "type", "target": "#a"},
        {"action": "open", "target": "file:///etc/passwd"},
        {"action": "read", "target": "h1", "writes": "yes"},
        {"action": "read", "target": "h1", "extra": 1},
    ]
    result = browser_flow.TOOL.call({"plan": plan_file(tmp_path, plan)})
    assert result.exit_code == 2
    text = result.text
    for needle in (
        "step 2: action must be one of",
        "step 3: target must be a non-empty string",
        "step 4: must be an object",
        "step 5: type needs a value",
        "step 6: open target must start with http",
        "step 7: writes must be true or false",
        "step 8: unknown key 'extra'",
    ):
        assert needle in text
    assert "step 1:" not in text
    assert "dry run:" not in text


def test_plan_must_be_a_nonempty_list(tmp_path):
    for bad in ({}, [], "x", 3):
        assert browser_flow.TOOL.call({"plan": plan_file(tmp_path, bad)}).exit_code == 2


def test_bad_json_and_missing_file(tmp_path):
    broken = tmp_path / "b.json"
    broken.write_text("{nope")
    assert browser_flow.TOOL.call({"plan": str(broken)}).exit_code == 2
    assert browser_flow.TOOL.call({"plan": str(tmp_path / "none.json")}).exit_code == 2


def test_plan_flag_is_required():
    assert browser_flow.TOOL.call({}).exit_code == 2


def test_dry_run_never_touches_the_network_or_browser(tmp_path, monkeypatch):
    import socket

    def blocked(*a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", blocked)
    plan = [{"action": "open", "target": "https://example.com"}]
    assert browser_flow.TOOL.call({"plan": plan_file(tmp_path, plan)}).exit_code == 0
