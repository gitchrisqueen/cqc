"""real_check: a real check, not a guess.

Decides whether one source file compiles by asking a real compiler (or
Python's own `compile()`), and never runs the program. When it cannot get a
real answer it says "cannot verify" and exits 0: that is not a failure.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import warnings
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .base import JsonDict, Tool, ToolResult, fail, usage_error

DESCRIPTION = "a real check, not a guess"

TIMEOUT_SECONDS = 10.0
MAX_DIAGNOSTIC_LINES = 5
MAX_DIAGNOSTIC_CHARS = 200

C_EXTENSIONS = (".c",)
CPP_EXTENSIONS = (".cc", ".cpp", ".cxx")
JAVA_EXTENSIONS = (".java",)
PYTHON_EXTENSIONS = (".py",)

# Phrases that mean the compiler itself is broken, not that the source is.
_BROKEN_COMPILER_MARKERS = (
    "installation problem",
    "cannot execute 'cc1",
    "unable to locate a java runtime",
    "no java runtime present",
)

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class CannotVerify(Exception):
    """No honest answer is available; the message says why."""


@dataclass
class Outcome:
    """Result of one check."""

    verdict: str
    exit_code: Optional[int] = None
    lines: List[str] = field(default_factory=list)


def _clean(line: str) -> str:
    """Drop control characters and cap the length of one diagnostic line."""
    return _CONTROL_CHARS.sub("", line)[:MAX_DIAGNOSTIC_CHARS]


def _diagnostics(stdout: str, stderr: str) -> List[str]:
    text = stderr if stderr.strip() else stdout
    lines = [_clean(line) for line in text.splitlines() if line.strip()]
    return lines[:MAX_DIAGNOSTIC_LINES]


def _run_compiler(command: Sequence[str]) -> Tuple[int, str, str]:
    """Run a compiler command with a timeout; the program under test never runs."""
    kwargs = {"start_new_session": True} if os.name == "posix" else {}
    try:
        proc = subprocess.Popen(
            list(command),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            **kwargs,
        )
    except OSError as exc:
        raise CannotVerify("could not start %s: %s" % (command[0], exc.strerror or exc))
    try:
        stdout, stderr = proc.communicate(timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            pass
        proc.communicate()
        raise CannotVerify("compiler timed out after %g seconds" % TIMEOUT_SECONDS)
    if proc.returncode < 0:
        raise CannotVerify("compiler was stopped by signal %d" % -proc.returncode)
    combined = (stdout + stderr).lower()
    if proc.returncode != 0 and any(marker in combined for marker in _BROKEN_COMPILER_MARKERS):
        raise CannotVerify("compiler installation problem")
    return proc.returncode, stdout, stderr


def _outcome(code: int, stdout: str, stderr: str) -> Outcome:
    if code == 0:
        return Outcome("compiles", code)
    return Outcome("does not compile", code, _diagnostics(stdout, stderr))


def _check_python(path: str) -> Outcome:
    """Compile with `compile()`: parses and byte-compiles, never executes."""
    with open(path, "rb") as handle:
        source = handle.read()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(source, path, "exec", dont_inherit=True)
    except SyntaxError as exc:
        line = "%s:%s: %s: %s" % (path, exc.lineno or 1, type(exc).__name__, exc.msg)
        return Outcome("does not compile", 1, [_clean(line)])
    except ValueError as exc:
        return Outcome("does not compile", 1, [_clean("%s: %s" % (path, exc))])
    except (RecursionError, MemoryError):
        raise CannotVerify("source is too deeply nested to compile here")
    return Outcome("compiles", 0)


def _check_c_family(path: str, extension: str) -> Outcome:
    if extension in C_EXTENSIONS:
        gcc = shutil.which("gcc")
        if gcc:
            command = [gcc, "-fsyntax-only", path]
        else:
            gpp = shutil.which("g++")
            if not gpp:
                raise CannotVerify("no C compiler found (looked for gcc and g++)")
            command = [gpp, "-x", "c", "-fsyntax-only", path]
    else:
        gpp = shutil.which("g++")
        if not gpp:
            raise CannotVerify("g++ not found")
        command = [gpp, "-fsyntax-only", path]
    return _outcome(*_run_compiler(command))


def _check_java(path: str) -> Outcome:
    javac = shutil.which("javac")
    if not javac:
        raise CannotVerify("javac not found")
    # -proc:none: never run annotation processors; classes go to a scratch directory.
    with tempfile.TemporaryDirectory(prefix="cqc-javac-") as out_dir:
        command = [javac, "-proc:none", "-d", out_dir, path]
        return _outcome(*_run_compiler(command))


def check(path: str) -> Outcome:
    """Check one file. Raises CannotVerify when no honest answer is possible."""
    if not os.path.isfile(path) or not os.access(path, os.R_OK):
        raise CannotVerify("file not found or not readable")
    extension = os.path.splitext(path)[1].lower()
    # An absolute path can never be read as a compiler option.
    target = os.path.abspath(path)
    if extension in PYTHON_EXTENSIONS:
        return _check_python(path)
    if extension in C_EXTENSIONS + CPP_EXTENSIONS:
        return _check_c_family(target, extension)
    if extension in JAVA_EXTENSIONS:
        return _check_java(target)
    raise CannotVerify("unsupported extension '%s'" % (extension or "none"))


def run(args: JsonDict) -> ToolResult:
    """Run the check for `--file PATH`."""
    path = args.get("file")
    if not path:
        return usage_error("real_check: pass --file PATH")
    path = str(path)
    try:
        outcome = check(path)
    except CannotVerify as exc:
        outcome = Outcome("cannot verify", None, ["reason: %s" % exc])
    code = "n/a" if outcome.exit_code is None else str(outcome.exit_code)
    lines = ["compiler exit code: %s" % code, "verdict: %s" % outcome.verdict]
    lines.extend(outcome.lines)
    text = "\n".join(lines)
    # Only a real "does not compile" is a failure; "cannot verify" exits 0.
    return fail(text) if outcome.verdict == "does not compile" else ToolResult(text)


TOOL = Tool(
    name="real_check",
    description=DESCRIPTION,
    properties={
        "file": {
            "type": "string",
            "description": "source file to check (.c .cc .cpp .cxx .java .py); never executed",
        },
    },
    run=run,
)
