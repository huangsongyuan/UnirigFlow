"""Environment health check: unirigflow-doctor [--json].

Never fails hard: reports what works (inspect always; postprocess needs Blender; rig needs the UniRig backend).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
from typing import Any

from . import __version__
from .backends import blender as blender_backend
from .backends import unirig
from .config import Settings, settings_from_env
from .errors import ToolError
from .safety import run_process


def _first_line(text: str | None) -> str | None:
    if not text:
        return None
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return None


def _blender_info(settings: Settings) -> dict[str, Any]:
    path = blender_backend.script_path()
    exe = None
    version = None
    try:
        exe = blender_backend.ensure_ready(settings)
        completed = run_process([str(exe), "--version"], timeout=20)
        version = _first_line(completed.stdout)
    except ToolError:
        exe = None
    return {"path": str(exe) if exe else None, "version": version, "script": str(path), "script_exists": path.is_file()}


def _gpu_info() -> dict[str, Any]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"nvidia_smi": False, "gpus": []}
    try:
        completed = run_process(
            [exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"], timeout=15
        )
        gpus = [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]
    except ToolError:
        gpus = []
    return {"nvidia_smi": True, "gpus": gpus}


def collect(settings: Settings) -> dict[str, Any]:
    blender = _blender_info(settings)
    unirig_status = unirig.backend_status(settings)
    unirig_ready = bool(unirig_status["python_exists"] and unirig_status["repo_exists"]) and bool(unirig.UNIRIG_COMMIT)
    gpu = _gpu_info()
    models_ready = settings.models_dir.is_dir() and any(settings.models_dir.iterdir())
    warnings: list[str] = []

    workspace_ok = settings.workspace.is_dir() and os.access(settings.workspace, os.W_OK)
    if not workspace_ok:
        warnings.append(f"workspace 不可写或不存在: {settings.workspace}")
    if blender["path"] is None:
        warnings.append("未找到 Blender：postprocess_rig / rig_character 不可用（设置 UNIRIGFLOW_BLENDER 或安装 Blender 4.2+）")
    if not gpu["nvidia_smi"]:
        warnings.append("未检测到 NVIDIA GPU（nvidia-smi）：rig_character 不可用")
    if not unirig_ready:
        warnings.append("UniRig 后端未安装（M1 提供安装脚本与权重拉取）：rig_character 不可用")
    if not models_ready:
        warnings.append(f"模型权重目录为空: {settings.models_dir}")

    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.machine()}",
        "workspace": {"path": str(settings.workspace), "ok": workspace_ok},
        "data_dir": str(settings.data_dir),
        "blender": blender,
        "gpu": gpu,
        "unirig": {**unirig_status, "commit_pinned": unirig.UNIRIG_COMMIT, "weights_dir": str(settings.models_dir), "weights_present": models_ready},
        "modes": {
            "inspect_rig": True,
            "postprocess_rig": blender["path"] is not None and bool(blender["script_exists"]),
            "rig_character": unirig_ready and bool(gpu["nvidia_smi"]),
        },
        "warnings": warnings,
    }


def render_text(info: dict[str, Any]) -> str:
    lines = [
        f"UniRigFlow {info['version']}  ·  Python {info['python']}  ·  {info['platform']}",
        f"  workspace : {info['workspace']['path']} ({'ok' if info['workspace']['ok'] else 'NOT WRITABLE'})",
        f"  data dir  : {info['data_dir']}",
        f"  blender   : {info['blender']['path'] or '未找到'}" + (f"  [{info['blender']['version']}]" if info["blender"]["version"] else ""),
        f"  gpu       : {', '.join(info['gpu']['gpus']) or '未检测到 NVIDIA GPU'}",
        f"  unirig    : {'ready' if info['unirig']['python_exists'] and info['unirig']['repo_exists'] else 'not installed'}  ({info['unirig']['python']})",
        "  tools     : " + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in info["modes"].items()),
    ]
    if info["warnings"]:
        lines.append("")
        lines.extend(f"  ! {w}" for w in info["warnings"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="unirigflow-doctor", description="UniRigFlow environment check")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args(argv)
    try:
        settings = settings_from_env()
    except (ValueError, OSError) as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2
    info = collect(settings)
    print(json.dumps(info, ensure_ascii=False, indent=2) if args.json else render_text(info))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
