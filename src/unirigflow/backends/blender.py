"""Blender backend: locate the binary and run blender_scripts/fix_rig.py headless."""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import ToolError
from ..safety import find_blender, run_process, tail_text


def script_path() -> Path:
    return Path(__file__).resolve().parent.parent / "blender_scripts" / "fix_rig.py"


def ensure_ready(settings: Settings) -> Path:
    blender = find_blender(settings.blender)
    if blender is None:
        raise ToolError(
            "BACKEND_MISSING",
            "未找到 Blender 可执行文件",
            hint="安装 Blender 4.2+ 并确保 blender 在 PATH 中，或设置 UNIRIGFLOW_BLENDER 为可执行文件绝对路径",
        )
    if not script_path().is_file():
        raise ToolError("BACKEND_MISSING", f"安装不完整，缺少脚本: {script_path()}")
    return blender


def run_fix_rig(
    settings: Settings,
    *,
    input_glb: Path,
    output_glb: Path,
    report_path: Path,
    options: dict[str, Any],
    cancel_event: threading.Event | None = None,
    progress: Callable[[float, str], None] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Invoke Blender headless. Returns (log_tail, report)."""
    blender = ensure_ready(settings)

    def emit(fraction: float, message: str) -> None:
        if progress is not None:
            with contextlib.suppress(Exception):
                progress(max(0.0, min(1.0, fraction)), message)

    emit(0.05, "Blender 后处理中")
    cmd = [
        str(blender),
        "--background",
        "--factory-startup",
        "--python-exit-code",
        "3",
        "--python",
        str(script_path()),
        "--",
        "--input",
        str(input_glb),
        "--output",
        str(output_glb),
        "--report",
        str(report_path),
        "--root-name",
        str(options["root_name"]),
        "--add-root",
        str(options["add_root"]),
        "--rename",
        str(options["rename"]),
        "--max-influences",
        str(options["max_influences"]),
        "--weight-threshold",
        str(options["weight_threshold"]),
    ]
    budget = max(1.0, settings.post_timeout)

    def on_tick(elapsed: float) -> None:
        emit(0.05 + 0.85 * min(elapsed / budget, 1.0), f"Blender 后处理中（{elapsed:.0f}s）")

    try:
        completed = run_process(
            cmd,
            timeout=settings.post_timeout,
            cwd=settings.workspace,
            cancel_event=cancel_event,
            on_tick=on_tick if progress is not None else None,
        )
    except ToolError as exc:
        emit(0.05, f"Blender 后处理失败: {exc.code}")
        raise
    log = tail_text((completed.stdout or "") + "\n" + (completed.stderr or ""))

    report: dict[str, Any] | None = None
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = None

    if completed.returncode != 0 or not report or not report.get("ok"):
        message = "Blender 后处理失败"
        if report and report.get("error"):
            message = f"Blender 后处理失败: {report['error']}"
        raise ToolError(
            "PROCESS_FAILED",
            message,
            hint="查看 log_tail；常见原因：输入不是有效的 glTF/GLB、Blender 版本过旧（需 4.2+）",
            log_tail=log,
            extra={"returncode": completed.returncode},
        )
    if not output_glb.is_file() or output_glb.stat().st_size == 0:
        raise ToolError("PROCESS_FAILED", "Blender 返回成功但没有生成输出文件", log_tail=log)
    emit(0.95, "Blender 后处理完成，写入输出")
    return log, report
