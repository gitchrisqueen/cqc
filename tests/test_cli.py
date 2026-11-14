"""Exact output and exit codes for the top-level commands."""

from __future__ import annotations

from conftest import TOOL_TABLE

HELP = (
    "cqc: applied AI, forward-deployed engineer\n"
    "\n"
    "USAGE     cqc <command>\n"
    "COMMANDS\n"
    "  mcp      connect my skills as tools\n"
    "  call     run one skill, read its report\n"
    "  about    who I am\n"
    "  hire     remote, Jacksonville FL\n"
)

CONNECT = (
    "● connecting to my skills over MCP\n"
    "  connected. 6 tools found:\n"
    "  llm_audit     grade an LLM stack, A to F\n"
    "  real_check    a real check, not a guess\n"
    "  drift_watch   live vs released mismatch\n"
    "  browser_flow  web automation, dry-run modes\n"
    "  ci_pipeline   Actions that fail closed\n"
    "  human_gate    drafts; a person publishes\n"
)

ABOUT_VERBOSE = (
    " ####   ####  \n"
    "#    # #    # \n"
    "#      #    # \n"
    "#      #  # # \n"
    "#    # #   ## \n"
    " ####   #### #\n"
    "\n"
    "Christopher Queen\n"
    "\n"
    "role      Applied AI / FDE\n"
    "base      Jacksonville FL, remote\n"
    "status    open to FDE roles\n"
    "builds    LLM systems, real checks\n"
    "stack     Python, FastAPI, React\n"
    "models    LangChain, LiteLLM\n"
    "rule      checks beat prompts\n"
    "off duty  billiards, books, fish\n"
)

HIRE = (
    "Remote from Jacksonville, FL.\n"
    "resume    https://christopherqueenconsulting.com/resume/\n"
    "audit     https://christopherqueenconsulting.com/ai-ops-audit/\n"
    "book      https://christopherqueenconsulting.com/schedule/\n"
    "email     christopher.queen@gmail.com\n"
)

SAMPLE = (
    "llm_audit: read-only, sample data\n"
    "spend efficiency  B  ████░\n"
    "reliability       C  ███░░\n"
    "observability     B  ████░\n"
    "governance        C  ███░░\n"
    "leverage          A  █████\n"
    "next: put a real check behind the model\n"
)


def test_help_variants_are_identical(cqc):
    for args in ([], ["--help"], ["-h"]):
        run = cqc(*args)
        assert (run.code, run.out, run.err) == (0, HELP, "")


def test_unknown_command_exits_2(cqc):
    run = cqc("frobnicate")
    assert run.code == 2
    assert "unknown command" in run.err


def test_about_line(cqc):
    run = cqc("about")
    assert (run.code, run.out) == (
        0,
        "Christopher Queen: Applied AI / FDE, Jacksonville FL, remote.\n",
    )


def test_about_verbose_is_exact_with_trailing_spaces(cqc):
    run = cqc("about", "--verbose")
    assert run.code == 0
    assert run.out == ABOUT_VERBOSE


def test_about_rejects_unknown_flag(cqc):
    assert cqc("about", "--nope").code == 2


def test_hire(cqc):
    run = cqc("hire")
    assert (run.code, run.out) == (0, HIRE)


def test_mcp_connect_skills_exact_output(cqc):
    run = cqc("mcp", "connect", "skills")
    assert (run.code, run.out, run.err) == (0, CONNECT, "")


def test_mcp_connect_rejects_other_targets(cqc):
    for args in (("mcp", "connect"), ("mcp", "connect", "other"), ("mcp", "bogus"), ("mcp",)):
        run = cqc(*args)
        assert run.code == 2, args
        assert "usage" in run.err


def test_connect_failure_goes_to_stderr_with_exit_1(monkeypatch, capsys):
    from cqc import cli, mcp_client

    monkeypatch.setattr(mcp_client, "default_command", lambda: ["cqc-no-such-binary-xyz"])
    code = cli.main(["mcp", "connect", "skills"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("connection failed: ")


def test_connect_failure_when_server_exits_early(monkeypatch, capsys):
    import sys

    from cqc import cli, mcp_client

    monkeypatch.setattr(
        mcp_client, "default_command", lambda: [sys.executable, "-c", "raise SystemExit(3)"]
    )
    assert cli.main(["mcp", "connect", "skills"]) == 1
    assert "connection failed: server exited with code 3" in capsys.readouterr().err


def test_call_without_tool_lists_tools(cqc):
    run = cqc("call")
    assert run.code == 2
    for name, _ in TOOL_TABLE:
        assert name in run.err


def test_call_unknown_tool_lists_tools(cqc):
    run = cqc("call", "nope")
    assert run.code == 2
    assert "unknown tool 'nope'" in run.err
    for name, _ in TOOL_TABLE:
        assert name in run.err


def test_call_llm_audit_sample_exact_output(cqc):
    run = cqc("call", "llm_audit", "--sample")
    assert (run.code, run.out, run.err) == (0, SAMPLE, "")


def test_call_llm_audit_needs_a_flag(cqc):
    run = cqc("call", "llm_audit")
    assert run.code == 2
    assert "--sample" in run.out


def test_call_exit_code_follows_the_tool(cqc, tmp_path):
    (tmp_path / "bad.py").write_text("def broken(:\n")
    assert cqc("call", "real_check", "--file", "bad.py").code == 1
