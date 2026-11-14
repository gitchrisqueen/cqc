"""A small MCP server over stdio.

Newline-delimited JSON-RPC 2.0, protocol version 2024-11-05. Handles
`initialize`, `notifications/initialized`, `ping`, `tools/list` and
`tools/call`; any other request gets error -32601.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Optional, TextIO

from . import __version__
from .tools import TOOLS, ToolResult, get_tool
from .tools.base import JsonDict

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "cqc-skills"

# Key under `_meta` in a tools/call result that carries the tool's exit code.
EXIT_CODE_META = "cqc/exitCode"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


class RpcError(Exception):
    """A JSON-RPC error to send back to the caller."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _error(request_id: Any, code: int, message: str) -> JsonDict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tools_list() -> JsonDict:
    return {
        "tools": [
            {"name": t.name, "description": t.description, "inputSchema": t.input_schema}
            for t in TOOLS
        ]
    }


def _run_tool(name: str, arguments: Any) -> ToolResult:
    tool = get_tool(name)
    if tool is None:
        raise RpcError(INVALID_PARAMS, "Unknown tool: %s" % name)
    try:
        return tool.call(arguments)
    except Exception as exc:  # a tool bug must not take the server down
        return ToolResult("%s: failed unexpectedly (%s)" % (name, type(exc).__name__), 1)


def _tools_call(params: Any) -> JsonDict:
    if not isinstance(params, dict) or not isinstance(params.get("name"), str):
        raise RpcError(INVALID_PARAMS, "tools/call needs a string 'name'")
    arguments = params.get("arguments")
    if arguments is None:
        arguments = {}
    result = _run_tool(params["name"], arguments)
    return {
        "content": [{"type": "text", "text": result.text}],
        "isError": result.is_error,
        "_meta": {EXIT_CODE_META: result.exit_code},
    }


def _dispatch(method: str, params: Any) -> JsonDict:
    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return _tools_list()
    if method == "tools/call":
        return _tools_call(params)
    raise RpcError(METHOD_NOT_FOUND, "Method not found: %s" % method)


def handle(message: Any) -> Optional[JsonDict]:
    """Handle one decoded message; returns the response, or None for no reply."""
    if not isinstance(message, dict):
        return _error(None, INVALID_REQUEST, "Invalid Request")
    method = message.get("method")
    if not isinstance(method, str):
        if "result" in message or "error" in message:
            return None  # a reply to something we never asked
        return _error(None, INVALID_REQUEST, "Invalid Request")
    if "id" not in message:
        return None  # notifications (such as notifications/initialized) get no reply
    request_id = message["id"]
    if isinstance(request_id, bool) or not isinstance(request_id, (int, str)):
        return _error(None, INVALID_REQUEST, "Invalid Request")
    try:
        result = _dispatch(method, message.get("params"))
    except RpcError as exc:
        return _error(request_id, exc.code, exc.message)
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def serve(stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> int:
    """Read one JSON-RPC message per line from stdin, answer on stdout, until EOF."""
    source = stdin if stdin is not None else sys.stdin
    sink = stdout if stdout is not None else sys.stdout
    for line in source:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            response: Optional[JsonDict] = _error(None, PARSE_ERROR, "Parse error")
        else:
            if isinstance(message, list):
                response = _error(None, INVALID_REQUEST, "Batch requests are not supported")
            else:
                response = handle(message)
        if response is not None:
            # ensure_ascii keeps the wire pure ASCII whatever the terminal encoding is.
            sink.write(json.dumps(response, separators=(",", ":")) + "\n")
            sink.flush()
    return 0
