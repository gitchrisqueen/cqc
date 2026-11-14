"""The `cqc` command line."""

from __future__ import annotations

import argparse
import sys
from typing import Any, Dict, List, Optional, Sequence

from . import mcp_client, mcp_server
from .tools import TOOLS, Tool, get_tool

HELP = """\
cqc: applied AI, forward-deployed engineer

USAGE     cqc <command>
COMMANDS
  mcp      connect my skills as tools
  call     run one skill, read its report
  about    who I am
  hire     remote, Jacksonville FL
"""

ABOUT_LINE = "Christopher Queen: Applied AI / FDE, Jacksonville FL, remote."

LOGO = (
    " ####   ####  ",
    "#    # #    # ",
    "#      #    # ",
    "#      #  # # ",
    "#    # #   ## ",
    " ####   #### #",
)

ABOUT_ROWS = (
    ("role", "Applied AI / FDE"),
    ("base", "Jacksonville FL, remote"),
    ("status", "open to FDE roles"),
    ("builds", "LLM systems, real checks"),
    ("stack", "Python, FastAPI, React"),
    ("models", "LangChain, LiteLLM"),
    ("rule", "checks beat prompts"),
    ("off duty", "billiards, books, fish"),
)

HIRE_LINES = (
    "Remote from Jacksonville, FL.",
    "resume    https://christopherqueenconsulting.com/resume/",
    "audit     https://christopherqueenconsulting.com/ai-ops-audit/",
    "book      https://christopherqueenconsulting.com/schedule/",
    "email     christopher.queen@gmail.com",
)

NAME_COLUMN = 14
HELP_FLAGS = ("-h", "--help")


def _eprint(text: str) -> None:
    print(text, file=sys.stderr)


def _utf8_stdio() -> None:
    """Make sure block characters and JSON survive any terminal encoding."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def cmd_about(args: Sequence[str]) -> int:
    """`cqc about [--verbose]`."""
    usage = "usage: cqc about [--verbose]"
    if not args:
        print(ABOUT_LINE)
        return 0
    if list(args) == ["--verbose"]:
        print("\n".join(LOGO))
        print()
        print("Christopher Queen")
        print()
        for key, value in ABOUT_ROWS:
            print("%s%s" % (key.ljust(10), value))
        return 0
    if args[0] in HELP_FLAGS:
        print(usage)
        return 0
    _eprint(usage)
    return 2


def cmd_hire(args: Sequence[str]) -> int:
    """`cqc hire`."""
    if args and args[0] in HELP_FLAGS:
        print("usage: cqc hire")
        return 0
    if args:
        _eprint("usage: cqc hire")
        return 2
    print("\n".join(HIRE_LINES))
    return 0


def cmd_mcp(args: Sequence[str]) -> int:
    """`cqc mcp serve` and `cqc mcp connect skills`."""
    usage = "usage: cqc mcp serve | cqc mcp connect skills"
    if list(args) == ["serve"]:
        return mcp_server.serve()
    if list(args) == ["connect", "skills"]:
        return _connect_skills()
    if args and args[0] in HELP_FLAGS:
        print(usage)
        return 0
    _eprint(usage)
    return 2


def _connect_skills() -> int:
    """Start the server as a subprocess, handshake, and list its tools."""
    try:
        with mcp_client.MCPClient() as client:
            tools = client.list_tools()
    except mcp_client.MCPClientError as exc:
        _eprint("connection failed: %s" % exc)
        return 1
    print("● connecting to my skills over MCP")
    print("  connected. %d tools found:" % len(tools))
    width = max([NAME_COLUMN] + [len(tool["name"]) + 2 for tool in tools])
    for tool in tools:
        print("  %s%s" % (tool["name"].ljust(width), tool["description"]))
    return 0


def _call_parser(tool: Tool) -> argparse.ArgumentParser:
    """Build an option parser from a tool's JSON schema."""
    parser = argparse.ArgumentParser(
        prog="cqc call %s" % tool.name, description=tool.description, allow_abbrev=False
    )
    types = {"string": str, "number": float, "integer": int}
    for key, spec in tool.properties.items():
        flag = "--" + key.replace("_", "-")
        if spec["type"] == "boolean":
            parser.add_argument(flag, dest=key, action="store_true", default=argparse.SUPPRESS,
                                help=spec.get("description"))
        else:
            parser.add_argument(flag, dest=key, type=types[spec["type"]], default=argparse.SUPPRESS,
                                help=spec.get("description"))
    return parser


def _tool_names() -> str:
    return ", ".join(tool.name for tool in TOOLS)


def cmd_call(args: Sequence[str]) -> int:
    """`cqc call <tool> [options]`: run one tool through the MCP client path."""
    usage = "usage: cqc call <tool> [options]\ntools: %s" % _tool_names()
    if args and args[0] in HELP_FLAGS:
        print(usage)
        return 0
    if not args:
        _eprint(usage)
        return 2
    tool = get_tool(args[0])
    if tool is None:
        _eprint("cqc call: unknown tool '%s'\n%s" % (args[0], usage))
        return 2
    parsed: Dict[str, Any] = vars(_call_parser(tool).parse_args(list(args[1:])))
    try:
        with mcp_client.MCPClient() as client:
            result = client.call_tool(tool.name, parsed)
    except mcp_client.MCPClientError as exc:
        _eprint("call failed: %s" % exc)
        return 1
    print(result.text)
    return result.exit_code


COMMANDS = {"mcp": cmd_mcp, "call": cmd_call, "about": cmd_about, "hire": cmd_hire}


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point; returns the process exit code."""
    _utf8_stdio()
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in HELP_FLAGS:
        print(HELP, end="")
        return 0
    handler = COMMANDS.get(args[0])
    if handler is None:
        _eprint("cqc: unknown command '%s'\n" % args[0] + HELP.rstrip("\n"))
        return 2
    return handler(args[1:])
