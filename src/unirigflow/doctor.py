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
from .maintenance import dir_stats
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
    gpu_runtime = unirig.gpu_status()
    unirig_ready = bool(
        unirig_status["python_exists"]
        and unirig_status["repo_exists"]
        and unirig_status["commit_ok"]
        and unirig_status["weights_present"]
    )
    gpu = _gpu_info()
    weights_ready = bool(unirig_status["weights_present"])
    warnings: list[str] = []

    workspace_ok = settings.workspace.is_dir() and os.access(settings.workspace, os.W_OK)
    if not workspace_ok:
        warnings.append(f"workspace 不可写或不存在: {settings.workspace}")
    if blender["path"] is None:
        warnings.append("未找到 Blender：postprocess_rig 不可用（设置 UNIRIGFLOW_BLENDER 或安装 Blender 4.2+）")
    if not gpu_runtime["available"]:
        warnings.append(f"{gpu_runtime['reason']}：rig_character 不可用")
    if not unirig_status["python_exists"] or not unirig_status["repo_exists"]:
        warnings.append("UniRig 后端未安装：在 Linux/WSL2 + NVIDIA GPU 上运行 ./install.sh；rig_character 不可用")
    elif not unirig_status["commit_ok"]:
        warnings.append(
            f"UniRig 源码版本与固定 commit 不一致（期望 {unirig.UNIRIG_COMMIT[:12]}，"
            f"已装 {unirig_status['commit_installed'] or '未知'}）：重新运行 ./install.sh"
        )
    elif not weights_ready:
        warnings.append(
            "UniRig 模型权重缺失（"
            + ", ".join(unirig_status["weights_missing"])
            + "）：运行 .venv/bin/python scripts/fetch_weights.py --yes"
        )

    log_count, log_bytes = dir_stats(settings.logs_dir, "rig-*.log")
    job_count, _job_bytes = dir_stats(settings.jobs_dir, "*.json")
    retention = {
        "logs": {
            "dir": str(settings.logs_dir),
            "files": log_count,
            "bytes": log_bytes,
            "max_files": settings.log_max_files,
            "max_age_days": settings.log_max_age_days,
        },
        "jobs": {
            "dir": str(settings.jobs_dir),
            "files": job_count,
            "max_files": settings.job_max_files,
            "max_age_days": settings.job_max_age_days,
        },
    }

    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.machine()}",
        "workspace": {"path": str(settings.workspace), "ok": workspace_ok},
        "data_dir": str(settings.data_dir),
        "blender": blender,
        "gpu": {**gpu, "runtime": gpu_runtime},
        "unirig": {
            **unirig_status,
            "commit_pinned": unirig.UNIRIG_COMMIT,
            "weights_dir": str(settings.models_dir),
            "weights_present": weights_ready,
        },
        "modes": {
            "inspect_rig": True,
            "postprocess_rig": blender["path"] is not None and bool(blender["script_exists"]),
            "rig_character": unirig_ready and bool(gpu_runtime["available"]),
        },
        "retention": retention,
        "warnings": warnings,
    }


def render_text(info: dict[str, Any]) -> str:
    u = info["unirig"]
    unirig_ready = bool(
        u["python_exists"] and u["repo_exists"] and u.get("commit_ok", False) and u.get("weights_present", False)
    )
    weights_text = "present" if u.get("weights_present") else f"missing {len(u.get('weights_missing', []))}"
    ret = info.get("retention", {})
    logs = ret.get("logs", {})
    jobs = ret.get("jobs", {})
    lines = [
        f"UniRigFlow {info['version']}  ·  Python {info['python']}  ·  {info['platform']}",
        f"  workspace : {info['workspace']['path']} ({'ok' if info['workspace']['ok'] else 'NOT WRITABLE'})",
        f"  data dir  : {info['data_dir']}",
        f"  blender   : {info['blender']['path'] or '未找到'}" + (f"  [{info['blender']['version']}]" if info["blender"]["version"] else ""),
        f"  gpu       : {', '.join(info['gpu']['gpus']) or '未检测到 NVIDIA GPU'}",
        f"  unirig    : {'ready' if unirig_ready else 'not ready'}  ({u['python']})",
        f"  commit    : installed={u.get('commit_installed') or '未安装'}  pinned={u.get('commit_pinned') or '未固定'}",
        f"  weights   : {weights_text}  ({u.get('weights_dir', '')})",
        "  tools     : " + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in info["modes"].items()),
    ]
    if logs:
        lines.append(
            f"  logs      : {logs['files']} files ({logs['bytes'] / 1024:.1f} KB)  "
            f"[keep {logs['max_files']} / {logs['max_age_days']:g}d]"
        )
    if jobs:
        lines.append(
            f"  jobs      : {jobs['files']} records  [keep {jobs['max_files']} / {jobs['max_age_days']:g}d]"
        )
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
