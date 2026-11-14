"""Shared helpers: run the real CLI in a subprocess, speak JSON-RPC to the server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

SRC = str(Path(__file__).resolve().parent.parent / "src")


def _env() -> Dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("GITHUB_TOKEN", None)
    return env


class Run:
    """Captured result of one CLI run."""

    def __init__(self, proc: "subprocess.CompletedProcess[str]") -> None:
        self.code = proc.returncode
        self.out = proc.stdout
        self.err = proc.stderr


@pytest.fixture
def cqc(tmp_path: Path):
    """Run `python -m cqc ...` inside tmp_path; returns a Run."""

    def run(*args: str, cwd: Optional[Path] = None, stdin: Optional[str] = None) -> Run:
        proc = subprocess.run(
            [sys.executable, "-m", "cqc", *args],
            cwd=str(cwd or tmp_path),
            env=_env(),
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        return Run(proc)

    return run


class Server:
    """A live `cqc mcp serve` subprocess for raw JSON-RPC tests."""

    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "cqc", "mcp", "serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=_env(),
        )

    def send(self, message: Dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def send_raw(self, text: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(text + "\n")
        self.proc.stdin.flush()

    def read(self) -> Dict[str, Any]:
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        assert line, "server closed stdout"
        return json.loads(line)

    def rpc(self, request_id: int, method: str, params: Optional[dict] = None) -> Dict[str, Any]:
        message: Dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        return self.read()

    def close(self) -> int:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.close()
        code = self.proc.wait(timeout=10)
        self.proc.stdout.close()
        if self.proc.stderr:
            self.proc.stderr.close()
        return code


@pytest.fixture
def server():
    srv = Server()
    try:
        yield srv
    finally:
        if srv.proc.poll() is None:
            srv.close()


TOOL_TABLE: List[tuple] = [
    ("llm_audit", "grade an LLM stack, A to F"),
    ("real_check", "a real check, not a guess"),
    ("drift_watch", "live vs released mismatch"),
    ("browser_flow", "web automation, dry-run modes"),
    ("ci_pipeline", "Actions that fail closed"),
    ("human_gate", "drafts; a person publishes"),
]
