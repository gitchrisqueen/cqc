"""human_gate: drafts; a person publishes.

A local approval gate. A draft is stored as pending, a person approves it,
and only then can it be "published". Publishing here is a local record only:
nothing is sent anywhere. State lives under `.cqc/drafts/` in the current
directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from .base import JsonDict, Tool, ToolResult, fail, usage_error

DESCRIPTION = "drafts; a person publishes"

STATE_DIR = Path(".cqc") / "drafts"
ID_PATTERN = re.compile(r"[0-9a-f]{8}")
STATUSES = ("pending", "approved", "published")
MAX_DRAFT_BYTES = 1024 * 1024
ACTIONS = ("draft", "list", "approve", "publish")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_atomic(path: Path, data: bytes) -> None:
    """Write a file so a reader never sees half of it."""
    handle, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(temp_name, str(path))
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _meta_path(draft_id: str) -> Path:
    return STATE_DIR / ("%s.json" % draft_id)


def _read_meta(draft_id: str) -> Optional[dict]:
    """Load a draft's record; None when it does not exist. Raises ValueError if damaged."""
    try:
        raw = _meta_path(draft_id).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        meta = json.loads(raw)
    except ValueError:
        raise ValueError("record is damaged")
    if not isinstance(meta, dict) or meta.get("status") not in STATUSES:
        raise ValueError("record is damaged")
    return meta


def _save_meta(draft_id: str, meta: dict) -> None:
    _write_atomic(_meta_path(draft_id), (json.dumps(meta, indent=2) + "\n").encode("utf-8"))


def _draft(path: str) -> ToolResult:
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_DRAFT_BYTES + 1)
    except OSError as exc:
        return usage_error("human_gate: cannot read %s: %s" % (path, exc.strerror or exc))
    if len(data) > MAX_DRAFT_BYTES:
        return usage_error("human_gate: draft is larger than %d bytes" % MAX_DRAFT_BYTES)
    digest = hashlib.sha256(data).hexdigest()
    draft_id = digest[:8]
    try:
        existing = _read_meta(draft_id)
    except ValueError as exc:
        return fail("human_gate: draft %s: %s" % (draft_id, exc))
    if existing is not None:
        if existing.get("sha256") != digest:
            return fail("human_gate: draft id %s collides with different content" % draft_id)
        return ToolResult("draft %s already stored (%s)" % (draft_id, existing["status"]))
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _write_atomic(STATE_DIR / ("%s.draft" % draft_id), data)
    _save_meta(
        draft_id,
        {"id": draft_id, "status": "pending", "sha256": digest, "created_at": _now()},
    )
    return ToolResult("draft %s pending approval" % draft_id)


def _list() -> ToolResult:
    rows: List[Tuple[str, str, str]] = []
    if STATE_DIR.is_dir():
        for path in STATE_DIR.glob("*.json"):
            if not ID_PATTERN.fullmatch(path.stem):
                continue
            try:
                meta = _read_meta(path.stem) or {}
            except ValueError:
                rows.append(("", path.stem, "unreadable"))
                continue
            rows.append((str(meta.get("created_at", "")), path.stem, meta.get("status", "unreadable")))
    if not rows:
        return ToolResult("no drafts")
    rows.sort()
    return ToolResult("\n".join("%s %s" % (draft_id, status) for _, draft_id, status in rows))


def _approve(draft_id: str) -> ToolResult:
    try:
        meta = _read_meta(draft_id)
    except ValueError as exc:
        return fail("human_gate: draft %s: %s" % (draft_id, exc))
    if meta is None:
        return fail("refused: draft %s not found" % draft_id)
    if meta["status"] == "published":
        return fail("refused: draft %s is published" % draft_id)
    if meta["status"] == "pending":
        meta["status"] = "approved"
        meta["approved_at"] = _now()
        _save_meta(draft_id, meta)
    return ToolResult("draft %s approved" % draft_id)


def _publish(draft_id: str) -> ToolResult:
    try:
        meta = _read_meta(draft_id)
    except ValueError as exc:
        return fail("human_gate: draft %s: %s" % (draft_id, exc))
    if meta is None:
        return fail("refused: draft %s not found" % draft_id)
    if meta["status"] != "approved":
        return fail("refused: draft %s is %s" % (draft_id, meta["status"]))
    meta["status"] = "published"
    meta["published_at"] = _now()
    _save_meta(draft_id, meta)
    return ToolResult("published %s (local record only)" % draft_id)


def run(args: JsonDict) -> ToolResult:
    """Run exactly one of `--draft FILE`, `--list`, `--approve ID`, `--publish ID`."""
    chosen = [name for name in ACTIONS if args.get(name)]
    if len(chosen) != 1:
        return usage_error("human_gate: pass exactly one of --draft, --list, --approve, --publish")
    action = chosen[0]
    if action == "draft":
        return _draft(str(args["draft"]))
    if action == "list":
        return _list()
    draft_id = str(args[action])
    # Validate before any filesystem access: no path can get through this pattern.
    if not ID_PATTERN.fullmatch(draft_id):
        return usage_error("human_gate: draft id must be 8 hex characters (0-9, a-f)")
    return _approve(draft_id) if action == "approve" else _publish(draft_id)


TOOL = Tool(
    name="human_gate",
    description=DESCRIPTION,
    properties={
        "draft": {"type": "string", "description": "file to store as a pending draft"},
        "list": {"type": "boolean", "description": "list drafts and their status"},
        "approve": {"type": "string", "description": "draft id (8 hex characters) to approve"},
        "publish": {
            "type": "string",
            "description": "draft id to publish; only approved drafts, as a local record",
        },
    },
    run=run,
)
