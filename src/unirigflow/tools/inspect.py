"""inspect_rig: read-only GLB health report (pure Python, no Blender, no GPU)."""

from __future__ import annotations

from typing import Any

from ..context import AppContext
from ..errors import ToolError
from ..glb import inspect_glb
from ..safety import resolve_in_workspace


def run_inspect(ctx: AppContext, glb_path: str) -> dict[str, Any]:
    settings = ctx.settings
    if not str(glb_path).strip():
        raise ToolError("INPUT_INVALID", "glb_path 不能为空")
    path = resolve_in_workspace(
        glb_path,
        settings.workspace,
        suffixes=(".glb",),
        max_bytes=settings.max_input_bytes,
        label="glb_path",
    )
    result = inspect_glb(path)
    result["path"] = str(path)
    return result
