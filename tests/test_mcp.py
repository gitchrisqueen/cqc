"""The MCP server, spoken to over a real pipe."""

from __future__ import annotations

from conftest import TOOL_TABLE


def init(server):
    reply = server.rpc(
        1,
        "initialize",
        {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
    )
    server.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return reply


def test_initialize(server):
    reply = init(server)
    assert reply["jsonrpc"] == "2.0"
    assert reply["id"] == 1
    assert reply["result"] == {
        "protocolVersion": "2024-11-05",
        "capabilities": {"tools": {}},
        "serverInfo": {"name": "cqc-skills", "version": "0.1.0"},
    }


def test_initialized_notification_gets_no_reply(server):
    init(server)
    # If the notification had produced a reply, it would arrive before this ping's.
    reply = server.rpc(2, "ping")
    assert reply == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_tools_list_matches_the_table(server):
    init(server)
    tools = server.rpc(2, "tools/list")["result"]["tools"]
    assert [(t["name"], t["description"]) for t in tools] == TOOL_TABLE
    for tool in tools:
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert isinstance(schema["properties"], dict)


def test_unknown_method_returns_32601(server):
    init(server)
    reply = server.rpc(7, "resources/list")
    assert reply["id"] == 7
    assert reply["error"]["code"] == -32601
    assert "result" not in reply


def test_unknown_notification_is_ignored(server):
    init(server)
    server.send({"jsonrpc": "2.0", "method": "notifications/whatever"})
    assert server.rpc(3, "ping")["id"] == 3


def test_tools_call_returns_text_content(server):
    init(server)
    result = server.rpc(2, "tools/call", {"name": "llm_audit", "arguments": {"sample": True}})["result"]
    assert result["isError"] is False
    assert result["content"][0]["type"] == "text"
    assert result["content"][0]["text"].startswith("llm_audit: read-only, sample data\n")


def test_tools_call_reports_tool_errors_as_is_error(server):
    init(server)
    result = server.rpc(2, "tools/call", {"name": "llm_audit", "arguments": {}})["result"]
    assert result["isError"] is True
    assert "--sample" in result["content"][0]["text"]


def test_tools_call_rejects_bad_arguments(server):
    init(server)
    result = server.rpc(2, "tools/call", {"name": "llm_audit", "arguments": {"sample": "yes"}})["result"]
    assert result["isError"] is True
    result = server.rpc(3, "tools/call", {"name": "llm_audit", "arguments": {"bogus": 1}})["result"]
    assert result["isError"] is True


def test_tools_call_unknown_tool_is_an_rpc_error(server):
    init(server)
    reply = server.rpc(2, "tools/call", {"name": "nope", "arguments": {}})
    assert reply["error"]["code"] == -32602


def test_malformed_json_gets_parse_error_and_server_survives(server):
    server.send_raw("{not json")
    reply = server.read()
    assert reply["error"]["code"] == -32700
    assert reply["id"] is None
    assert server.rpc(1, "ping")["result"] == {}


def test_non_object_message_is_invalid_request(server):
    server.send_raw("42")
    assert server.read()["error"]["code"] == -32600


def test_server_exits_zero_when_stdin_closes(server):
    init(server)
    assert server.close() == 0


def test_stdout_carries_only_json_rpc(server):
    init(server)
    server.rpc(2, "tools/list")
    server.proc.stdin.close()
    rest = server.proc.stdout.read()
    assert rest == ""
    server.proc.wait(timeout=10)
