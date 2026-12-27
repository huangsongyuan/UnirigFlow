"""inspect_rig: read-only GLB health report (pure Python, no Blender, no GPU)."""

from __future__ import annotations

from typing import Any

from ..context import AppContext
from ..errors import ToolError
from ..glb import inspect_glb
from ..safety import ALLOWED_INPUT_SUFFIXES, resolve_in_workspace

_NON_GLB_HINTS = {
    ".gltf": "inspect_rig 只解析二进制 .glb；请在 Blender 中导出为 glTF Binary (.glb) 后重试",
    ".fbx": "inspect_rig 只解析 .glb；请先运行 rig_character（支持 .fbx 输入）生成 rigged GLB，再检查",
    ".obj": "inspect_rig 只解析 .glb；请先运行 rig_character / postprocess_rig 生成 GLB，或用 Blender 导出 .glb",
}


def run_inspect(ctx: AppContext, glb_path: str) -> dict[str, Any]:
    settings = ctx.settings
    if not str(glb_path).strip():
        raise ToolError("INPUT_INVALID", "glb_path 不能为空")
    path = resolve_in_workspace(
        glb_path,
        settings.workspace,
        suffixes=ALLOWED_INPUT_SUFFIXES,
        max_bytes=settings.max_input_bytes,
        label="glb_path",
    )
    suffix = path.suffix.lower()
    if suffix != ".glb":
        raise ToolError(
            "INPUT_INVALID",
            f"inspect_rig 只支持二进制 .glb，收到的是 {suffix} 文件: {path.name}",
            hint=_NON_GLB_HINTS.get(suffix, "请先用 Blender 导出为 .glb 后重试"),
        )
    result = inspect_glb(path)
    result["path"] = str(path)
    return result
