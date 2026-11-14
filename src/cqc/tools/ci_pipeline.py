"""ci_pipeline: Actions that fail closed.

Scans GitHub Actions workflow files as plain text (no YAML parser) for four
things that quietly fail open: actions not pinned to a commit SHA, a missing
top-level `permissions:` key, the `pull_request_target` trigger, and
`curl | sh` installs.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Tuple

from .base import JsonDict, Tool, ToolResult, fail, usage_error

DESCRIPTION = "Actions that fail closed"

USES_LINE = re.compile(r"""^\s*(?:-\s+)?uses:\s*(?:"([^"]*)"|'([^']*)'|([^\s#]+))""")
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
TOP_LEVEL_PERMISSIONS = re.compile(r"^permissions\s*:")
PULL_REQUEST_TARGET = re.compile(r"\bpull_request_target\b")
PIPE_TO_SHELL = re.compile(
    r"\b(?:curl|wget)\b[^|\n]{0,500}\|\s*(?:sudo(?:\s+-\S+)?\s+)?(?:ba|da|z)?sh\b"
)
TRAILING_COMMENT = re.compile(r"\s#.*$")

Finding = Tuple[str, int, str]


def _is_pinned(ref: str) -> bool:
    """True for `owner/name@<40 hex characters>`."""
    name, at, sha = ref.rpartition("@")
    return bool(name) and bool(at) and not any(c.isspace() for c in name) and bool(
        COMMIT_SHA.fullmatch(sha)
    )


def scan_text(name: str, text: str) -> List[Finding]:
    """Scan one workflow's text; returns (file, line, message) findings."""
    findings: List[Finding] = []
    lines = text.splitlines()
    if not any(TOP_LEVEL_PERMISSIONS.match(line) for line in lines):
        findings.append((name, 1, "no top-level permissions: key (the default token scope applies)"))
    for number, line in enumerate(lines, start=1):
        if line.lstrip().startswith("#"):
            continue
        uses = USES_LINE.match(line)
        if uses:
            ref = next(group for group in uses.groups() if group is not None).strip()
            if ref and not ref.startswith(("./", "docker://")) and not _is_pinned(ref):
                findings.append(
                    (name, number, "uses: %s is not pinned to a 40-hex commit SHA" % ref)
                )
        code = TRAILING_COMMENT.sub("", line)
        if PULL_REQUEST_TARGET.search(code):
            findings.append(
                (name, number, "pull_request_target runs in the base repo context with its secrets")
            )
        if PIPE_TO_SHELL.search(code):
            findings.append((name, number, "downloads a script and pipes it straight to a shell"))
    return findings


def run(args: JsonDict) -> ToolResult:
    """Scan DIR/.github/workflows for `--path DIR` (default: the current directory)."""
    root = Path(str(args.get("path") or "."))
    workflows = root / ".github" / "workflows"
    files = []
    if workflows.is_dir():
        files = sorted(
            path
            for path in workflows.iterdir()
            if path.suffix in (".yml", ".yaml") and path.is_file()
        )
    if not files:
        return usage_error("ci_pipeline: no workflow files found in %s" % workflows)
    findings: List[Finding] = []
    for path in files:
        name = ".github/workflows/%s" % path.name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            findings.append((name, 1, "cannot read this file"))
            continue
        findings.extend(scan_text(name, text))
    findings.sort(key=lambda item: (item[0], item[1]))
    lines = ["%s:%d: %s" % finding for finding in findings]
    if not findings:
        lines.append("verdict: fails closed")
        return ToolResult("\n".join(lines))
    lines.append("verdict: %d findings" % len(findings))
    return fail("\n".join(lines))


TOOL = Tool(
    name="ci_pipeline",
    description=DESCRIPTION,
    properties={
        "path": {
            "type": "string",
            "description": "repository directory holding .github/workflows",
            "default": ".",
        },
    },
    run=run,
)
