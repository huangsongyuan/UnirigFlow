"""postprocess_rig: run Blender headless on a rigged GLB and return a Godot-ready asset."""

from __future__ import annotations

import contextlib
import json
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..backends import blender as blender_backend
from ..context import AppContext
from ..errors import ToolError
from ..safety import FileLock, atomic_replace, output_path, resolve_in_workspace

POSTPROCESS_SUFFIXES = (".glb", ".gltf")


class PostprocessOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_name: str = Field(default="root", pattern=r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
    add_root: Literal["auto", "always", "never"] = "auto"
    rename: Literal["keep", "normalize"] = "normalize"
    max_influences: int = Field(default=4, ge=1, le=8)
    weight_threshold: float = Field(default=0.01, ge=0.0, le=0.5)


class PostprocessParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rigged_path: str
    output_name: str | None = None
    options: PostprocessOptions = Field(default_factory=PostprocessOptions)


def validate_postprocess(ctx: AppContext, params: PostprocessParams) -> tuple[Path, Path]:
    """Validate paths and backend before doing any work; returns (input_path, output_path)."""
    settings = ctx.settings
    src = resolve_in_workspace(
        params.rigged_path,
        settings.workspace,
        suffixes=POSTPROCESS_SUFFIXES,
        max_bytes=settings.max_input_bytes,
        label="rigged_path",
    )
    dst = output_path(settings.workspace, params.output_name, src.stem + "_godot", suffix=".glb")
    if dst == src:
        raise ToolError("INPUT_INVALID", "输出路径与输入相同，会覆盖输入文件", hint="换一个 output_name，或把输入放到 workspace 根目录")
    blender_backend.ensure_ready(settings)
    return src, dst


def run_postprocess(
    ctx: AppContext,
    params: PostprocessParams,
    *,
    cancel_event: threading.Event | None = None,
    progress: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    settings = ctx.settings

    def emit(fraction: float, message: str) -> None:
        if progress is not None:
            with contextlib.suppress(Exception):
                progress(max(0.0, min(1.0, fraction)), message)

    src, dst = validate_postprocess(ctx, params)
    tmp_out = dst.with_name(f".tmp-{uuid.uuid4().hex[:8]}.glb")
    tmp_report = dst.with_name(f".tmp-{uuid.uuid4().hex[:8]}.report.json")
    started = time.monotonic()
    try:
        emit(0.0, "等待 GPU 锁（heavy.lock）")
        with FileLock(settings.data_dir / "locks" / "heavy.lock", cancel_event=cancel_event):
            log, report = blender_backend.run_fix_rig(
                settings,
                input_glb=src,
                output_glb=tmp_out,
                report_path=tmp_report,
                options=params.options.model_dump(),
                cancel_event=cancel_event,
                progress=progress,
            )
        atomic_replace(tmp_out, dst)
        report_doc = {
            "tool": "postprocess_rig",
            "input": src.name,
            "output": dst.name,
            "options": params.options.model_dump(),
            "duration_s": round(time.monotonic() - started, 2),
            **report,
        }
        report_dst = dst.with_name(f"{dst.stem}_report.json")
        report_dst.write_text(json.dumps(report_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        emit(1.0, f"完成: {dst.name}")
    finally:
        for tmp in (tmp_out, tmp_report):
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
    return {
        "ok": True,
        "output_path": str(dst),
        "report_path": str(report_dst),
        "report": report_doc,
        "log_tail": log[-1500:],
    }


def make_params(rigged_path: str, output_name: str | None, options: dict[str, Any] | None) -> PostprocessParams:
    try:
        return PostprocessParams.model_validate({"rigged_path": rigged_path, "output_name": output_name, "options": options or {}})
    except ValidationError as exc:
        raise ToolError("INPUT_INVALID", f"参数无效: {exc.errors()[0].get('msg', str(exc))}", extra={"errors": exc.errors()[:5]}) from exc
