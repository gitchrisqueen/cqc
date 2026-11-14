"""The six tools, in display order."""

from __future__ import annotations

from typing import Optional, Tuple

from . import browser_flow, ci_pipeline, drift_watch, human_gate, llm_audit, real_check
from .base import Tool, ToolResult

TOOLS: Tuple[Tool, ...] = (
    llm_audit.TOOL,
    real_check.TOOL,
    drift_watch.TOOL,
    browser_flow.TOOL,
    ci_pipeline.TOOL,
    human_gate.TOOL,
)


def get_tool(name: str) -> Optional[Tool]:
    """Look a tool up by name."""
    for tool in TOOLS:
        if tool.name == name:
            return tool
    return None


__all__ = ["TOOLS", "Tool", "ToolResult", "get_tool"]
