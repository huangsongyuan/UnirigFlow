"""Error taxonomy shared by every tool.

Every failure is raised as ToolError and serialised as {"ok": False, "code", "message", ...}
so MCP clients (and the Agent behind them) can react to the code instead of parsing prose.
"""

from __future__ import annotations

from typing import Any

ERROR_CODES = (
    "INPUT_INVALID",
    "PATH_DENIED",
    "BACKEND_MISSING",
    "GPU_UNAVAILABLE",
    "TIMEOUT",
    "PROCESS_FAILED",
    "CANCELLED",
    "NOT_FOUND",
    "INTERNAL",
)


class ToolError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        hint: str | None = None,
        log_tail: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code: {code}")
        text = f"[{code}] {message}"
        if hint:
            text += f" — {hint}"
        super().__init__(text)
        self.code = code
        self.message = message
        self.hint = hint
        self.log_tail = log_tail
        self.extra = extra or {}

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"ok": False, "code": self.code, "message": self.message}
        if self.hint:
            data["hint"] = self.hint
        if self.log_tail:
            data["log_tail"] = self.log_tail
        data.update(self.extra)
        return data
