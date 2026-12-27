"""rig_character: validate input, take the heavy lock and run pinned UniRig inference."""

from __future__ import annotations

import contextlib
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..backends import unirig
from ..config import Settings
from ..context import AppContext
from ..errors import ToolError
from ..safety import ALLOWED_INPUT_SUFFIXES, FileLock, atomic_replace, output_path, resolve_in_workspace


class RigParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_path: str
    output_name: str | None = None
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


def _destination(settings: Settings, params: RigParams, src: Path) -> Path:
    dst = output_path(settings.workspace, params.output_name, src.stem + "_rigged", suffix=".glb")
    if dst == src:
        raise ToolError(
            "INPUT_INVALID",
            "输出路径与输入相同，会覆盖输入文件",
            hint="换一个 output_name，或把输入放到 workspace 根目录",
        )
    return dst


def validate_rig(ctx: AppContext, params: RigParams) -> Path:
    """Path whitelist + output conflict + backend readiness; raises before any job is queued."""
    settings = ctx.settings
    src = resolve_in_workspace(
        params.model_path,
        settings.workspace,
        suffixes=ALLOWED_INPUT_SUFFIXES,
        max_bytes=settings.max_input_bytes,
        label="model_path",
    )
    _destination(settings, params, src)
    unirig.ensure_ready(settings)
    return src


def run_rig(
    ctx: AppContext,
    params: RigParams,
    *,
    cancel_event: threading.Event | None = None,
    progress: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    settings = ctx.settings

    def emit(fraction: float, message: str) -> None:
        if progress is not None:
            with contextlib.suppress(Exception):
                progress(max(0.0, min(1.0, fraction)), message)

    src = validate_rig(ctx, params)
    dst = _destination(settings, params, src)
    tmp_out = dst.with_name(f".tmp-{uuid.uuid4().hex[:8]}.glb")
    started = time.monotonic()
    try:
        emit(0.0, "等待 GPU 锁（heavy.lock）")
        with FileLock(settings.data_dir / "locks" / "heavy.lock", cancel_event=cancel_event):
            info = unirig.run_rig(
                settings,
                input_model=src,
                output_tmp=tmp_out,
                seed=params.seed,
                cancel_event=cancel_event,
                progress=progress,
            )
        if not tmp_out.is_file() or tmp_out.stat().st_size == 0:
            raise ToolError(
                "PROCESS_FAILED",
                "UniRig 推理结束但没有生成有效的输出文件",
                hint="查看日志确认上游是否吞掉了内部异常",
                log_tail=info.get("log_tail"),
                extra={"log_path": info.get("log_path")},
            )
        atomic_replace(tmp_out, dst)
        emit(1.0, f"完成: {dst.name}")
    finally:
        with contextlib.suppress(OSError):
            tmp_out.unlink(missing_ok=True)
    return {
        "ok": True,
        "output_path": str(dst),
        "rigged_path": str(dst),
        "duration_s": info.get("duration_s", round(time.monotonic() - started, 2)),
        "warnings": list(info.get("warnings", [])),
        "log_path": info.get("log_path"),
        "log_tail": info.get("log_tail", ""),
    }


def make_params(model_path: str, output_name: str | None, seed: int) -> RigParams:
    try:
        return RigParams.model_validate({"model_path": model_path, "output_name": output_name, "seed": seed})
    except ValidationError as exc:
        raise ToolError("INPUT_INVALID", f"参数无效: {exc.errors()[0].get('msg', str(exc))}", extra={"errors": exc.errors()[:5]}) from exc
