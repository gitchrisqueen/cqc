"""Shared types for the six tools."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

JsonDict = Dict[str, Any]

USAGE_ERROR = 2


@dataclass(frozen=True)
class ToolResult:
    """What a tool returns: report text and a process-style exit code."""

    text: str
    exit_code: int = 0

    @property
    def is_error(self) -> bool:
        return self.exit_code != 0


def fail(text: str, exit_code: int = 1) -> ToolResult:
    """A failed run: the check found a problem or could not finish."""
    return ToolResult(text, exit_code)


def usage_error(text: str) -> ToolResult:
    """The caller passed bad input (exit code 2)."""
    return ToolResult(text, USAGE_ERROR)


def _matches(kind: str, value: Any) -> bool:
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def validate_arguments(properties: JsonDict, arguments: Any) -> Optional[str]:
    """Return a problem description, or None when the arguments fit the schema."""
    if not isinstance(arguments, dict):
        return "arguments must be an object"
    for key, value in arguments.items():
        spec = properties.get(key)
        if spec is None:
            return "unknown argument '%s'" % key
        if not _matches(spec["type"], value):
            return "argument '%s' must be a %s" % (key, spec["type"])
    return None


@dataclass(frozen=True)
class Tool:
    """One tool: a name, a one-line description, a schema and a runner."""

    name: str
    description: str
    properties: JsonDict
    run: Callable[[JsonDict], ToolResult]
    required: Tuple[str, ...] = ()

    @property
    def input_schema(self) -> JsonDict:
        schema: JsonDict = {
            "type": "object",
            "properties": self.properties,
            "additionalProperties": False,
        }
        if self.required:
            schema["required"] = list(self.required)
        return schema

    def call(self, arguments: Any) -> ToolResult:
        """Validate the arguments against the schema, then run the tool."""
        problem = validate_arguments(self.properties, arguments)
        if problem:
            return usage_error("%s: %s" % (self.name, problem))
        return self.run(arguments)
