"""A small MCP client that talks to `cqc mcp serve` over a pipe."""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from types import TracebackType
from typing import IO, Any, Dict, List, Optional, Sequence, Type

from . import __version__
from .mcp_server import EXIT_CODE_META, PROTOCOL_VERSION

HANDSHAKE_TIMEOUT = 30.0
CALL_TIMEOUT = 60.0


class MCPClientError(Exception):
    """The server could not be started, or it broke the protocol."""


@dataclass(frozen=True)
class CallResult:
    """A decoded tools/call result."""

    text: str
    is_error: bool
    exit_code: int


def default_command() -> List[str]:
    """Command that starts the server with the same interpreter."""
    return [sys.executable, "-m", "cqc", "mcp", "serve"]


def _pump(stream: IO[str], lines: "queue.Queue[Optional[str]]") -> None:
    """Copy lines from the server's stdout into a queue; None marks EOF."""
    try:
        for line in stream:
            lines.put(line)
    except (OSError, ValueError):
        pass
    finally:
        lines.put(None)


class MCPClient:
    """Start a server subprocess, handshake, then list or call tools."""

    def __init__(
        self, command: Optional[Sequence[str]] = None, timeout: float = HANDSHAKE_TIMEOUT
    ) -> None:
        self._command = list(command) if command else default_command()
        self._timeout = timeout
        self._next_id = 0
        self._proc: Optional["subprocess.Popen[str]"] = None
        self._stderr: Optional[IO[bytes]] = None
        self._lines: "queue.Queue[Optional[str]]" = queue.Queue()

    def __enter__(self) -> "MCPClient":
        try:
            self._start()
            self._handshake()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        self.close()

    def _start(self) -> None:
        self._stderr = tempfile.TemporaryFile()
        try:
            self._proc = subprocess.Popen(
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except OSError as exc:
            raise MCPClientError("could not start the server: %s" % (exc.strerror or exc))
        assert self._proc.stdout is not None
        threading.Thread(target=_pump, args=(self._proc.stdout, self._lines), daemon=True).start()

    def _handshake(self) -> None:
        result = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "cqc", "version": __version__},
            },
        )
        if result.get("protocolVersion") != PROTOCOL_VERSION:
            raise MCPClientError(
                "server speaks protocol %r, expected %r"
                % (result.get("protocolVersion"), PROTOCOL_VERSION)
            )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _exit_reason(self) -> str:
        """Describe why the server is gone, with the last line it wrote to stderr."""
        assert self._proc is not None
        try:
            code = self._proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            return "server stopped responding"
        reason = "server exited with code %s" % code
        if self._stderr is not None:
            self._stderr.seek(0)
            tail = self._stderr.read()[-2000:].decode("utf-8", errors="replace").strip()
            if tail:
                reason += ": " + tail.splitlines()[-1][:200]
        return reason

    def _send(self, message: Dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        try:
            self._proc.stdin.write(json.dumps(message) + "\n")
            self._proc.stdin.flush()
        except (OSError, ValueError):
            raise MCPClientError(self._exit_reason())

    def request(
        self, method: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None
    ) -> Dict[str, Any]:
        """Send one request and wait for its response; returns the `result` object."""
        self._next_id += 1
        request_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
        deadline = time.monotonic() + (timeout if timeout is not None else self._timeout)
        while True:
            try:
                line = self._lines.get(timeout=max(deadline - time.monotonic(), 0.0))
            except queue.Empty:
                raise MCPClientError("timed out waiting for %s" % method)
            if line is None:
                raise MCPClientError(self._exit_reason())
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict) or message.get("id") != request_id:
                continue
            if "error" in message:
                error = message["error"]
                detail = error.get("message") if isinstance(error, dict) else error
                raise MCPClientError("%s failed: %s" % (method, detail))
            result = message.get("result")
            if not isinstance(result, dict):
                raise MCPClientError("%s returned no result" % method)
            return result

    def list_tools(self) -> List[Dict[str, Any]]:
        """tools/list: the server's tools, each with a name and a description."""
        tools = self.request("tools/list").get("tools")
        if not isinstance(tools, list):
            raise MCPClientError("tools/list returned no tool list")
        for tool in tools:
            if not (
                isinstance(tool, dict)
                and isinstance(tool.get("name"), str)
                and isinstance(tool.get("description"), str)
            ):
                raise MCPClientError("tools/list returned a malformed tool")
        return tools

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> CallResult:
        """tools/call: run one tool and decode its text result."""
        result = self.request(
            "tools/call", {"name": name, "arguments": arguments}, timeout=CALL_TIMEOUT
        )
        content = result.get("content")
        if not isinstance(content, list):
            raise MCPClientError("tools/call returned no content")
        text = "\n".join(
            item["text"]
            for item in content
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str)
        )
        is_error = bool(result.get("isError"))
        meta = result.get("_meta")
        code = meta.get(EXIT_CODE_META) if isinstance(meta, dict) else None
        if isinstance(code, bool) or not isinstance(code, int):
            code = 1 if is_error else 0
        return CallResult(text, is_error, code)

    def close(self) -> None:
        """Stop the server: close its stdin, then terminate it if it lingers."""
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            if proc.stdout:
                proc.stdout.close()
        if self._stderr is not None:
            self._stderr.close()
            self._stderr = None
