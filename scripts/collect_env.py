#!/usr/bin/env python3
"""Collect environment info for GPU validation (for docs/install-matrix.md).

Run after ./install.sh --with-weights --yes on the GPU machine:
    .venv/bin/python scripts/collect_env.py --output workspace/gpu-validation.md

Only reads local versions/status; prints nothing secret and never downloads.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from unirigflow import __version__  # noqa: E402
from unirigflow.config import Settings, settings_from_env  # noqa: E402
from unirigflow.doctor import collect  # noqa: E402

UNIRIG_PACKAGES = ("torchvision", "spconv", "cumm", "torch_scatter", "torch_cluster", "flash_attn")

UNIRIG_VERSION_CODE = r"""
import json, sys
out = {"python": sys.version.split()[0]}
try:
    import torch
    out["torch"] = torch.__version__
    out["torch_cuda"] = torch.version.cuda
    out["cuda_available"] = bool(torch.cuda.is_available())
    if out["cuda_available"]:
        out["cuda_device"] = torch.cuda.get_device_name(0)
except Exception as exc:
    out["torch_error"] = str(exc)
for mod in __PACKAGES__:
    try:
        m = __import__(mod)
        out[mod] = getattr(m, "__version__", "installed")
    except Exception:
        out[mod] = None
print(json.dumps(out))
""".replace("__PACKAGES__", repr(UNIRIG_PACKAGES))


def _run(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def _nvidia_smi() -> dict[str, Any]:
    info: dict[str, Any] = {"available": False, "gpus": [], "cuda_version": None, "raw": ""}
    code, out, _err = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
    if code == 0 and out.strip():
        info["available"] = True
        info["gpus"] = [line.strip() for line in out.splitlines() if line.strip()]
    code, out, _err = _run(["nvidia-smi"])
    if code == 0:
        info["raw"] = out
        match = re.search(r"CUDA Version:\s*([0-9]+\.[0-9]+)", out)
        if match:
            info["cuda_version"] = match.group(1)
    return info


def _unirig_packages(settings: Settings) -> dict[str, Any]:
    python = settings.unirig_python
    if not python.is_file():
        return {"python_exists": False, "path": str(python)}
    code, out, err = _run([str(python), "-c", UNIRIG_VERSION_CODE], timeout=60)
    if code != 0:
        return {"python_exists": True, "path": str(python), "error": (err or out).strip()[-500:]}
    try:
        data = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        data = {"error": out.strip()[-500:]}
    return {"python_exists": True, "path": str(python), **data}


def _torch_variant(package_info: dict[str, Any]) -> str:
    """Extract the CUDA build tag from torch.__version__ (for example 2.7.1+cu126 -> cu126)."""
    torch_version = package_info.get("torch")
    if not isinstance(torch_version, str):
        return "未知"
    match = re.search(r"\+(cu[0-9]+)", torch_version)
    if match:
        return match.group(1)
    # Older torch builds do not always carry a local tag; fall back to torch.version.cuda.
    cuda = package_info.get("torch_cuda")
    if isinstance(cuda, str):
        match = re.match(r"([0-9]+)\.([0-9]+)", cuda)
        if match:
            return "cu" + match.group(1) + match.group(2)
    return "未知"


def collect_environment(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or settings_from_env()
    doctor = collect(settings)
    packages = _unirig_packages(settings)
    return {
        "collected_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "unirigflow_version": __version__,
        "system": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
            "is_wsl": "microsoft" in platform.release().lower()
            or "microsoft" in platform.version().lower(),
        },
        "nvidia_smi": _nvidia_smi(),
        "doctor": doctor,
        "unirig_packages": packages,
        "torch_variant": _torch_variant(packages),
    }


def _val(info: dict[str, Any], *path: str, default: str = "未知") -> str:
    cur: Any = info
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    if cur is None or cur == "":
        return default
    return str(cur)


def render_markdown(info: dict[str, Any]) -> str:
    system = info.get("system", {})
    nv = info.get("nvidia_smi", {})
    doctor = info.get("doctor", {})
    pkg = info.get("unirig_packages", {})
    unirig = doctor.get("unirig", {})
    modes = doctor.get("modes", {})
    gpus = nv.get("gpus") or doctor.get("gpu", {}).get("gpus") or []
    gpu_text = "; ".join(gpus) if gpus else "未检测到 NVIDIA GPU"
    commit = unirig.get("commit_installed") or "未安装"
    pinned = unirig.get("commit_pinned") or "未知"
    weights = "present" if unirig.get("weights_present") else "missing"
    lines = [
        "# UniRigFlow GPU 验证报告",
        "",
        f"- 采集时间 (UTC): {info.get('collected_at', '')}",
        f"- UniRigFlow: {info.get('unirigflow_version', '')}",
        f"- 平台: {system.get('platform', '')} ({system.get('machine', '')}), Python {system.get('python', '')}",
        f"- WSL: {'是' if system.get('is_wsl') else '否'}",
        "",
        "## 环境",
        "",
        "| 项目 | 值 |",
        "|---|---|",
        f"| GPU | {gpu_text} |",
        f"| 驱动支持 CUDA | {nv.get('cuda_version') or '未知'} |",
        f"| torch 变体 | {info.get('torch_variant', '未知')} |",
        f"| UniRig venv Python | {pkg.get('python') or '不可用'} |",
        f"| torch | {pkg.get('torch') or '不可用'} |",
        f"| torch CUDA | {pkg.get('torch_cuda') or '未知'} |",
        f"| torch.cuda.is_available() | {pkg.get('cuda_available')} |",
        f"| torchvision | {pkg.get('torchvision') or '未安装'} |",
        f"| spconv | {pkg.get('spconv') or '未安装'} |",
        f"| cumm | {pkg.get('cumm') or '未安装'} |",
        f"| torch_scatter | {pkg.get('torch_scatter') or '未安装'} |",
        f"| torch_cluster | {pkg.get('torch_cluster') or '未安装'} |",
        f"| flash_attn | {pkg.get('flash_attn') or '未安装（使用兼容实现）'} |",
        f"| UniRig commit (installed) | {commit} |",
        f"| UniRig commit (pinned) | {pinned} |",
        f"| 权重 | {weights} |",
        f"| Blender | {_val(doctor, 'blender', 'version', default='未找到')} |",
        "| 工具模式 | " + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in modes.items()) + " |",
        "",
    ]
    if pkg.get("error") or pkg.get("torch_error"):
        lines.extend(["## 错误", "", f"- {pkg.get('error') or pkg.get('torch_error')}", ""])
    warnings = doctor.get("warnings") or []
    if warnings:
        lines.append("## doctor 警告")
        lines.append("")
        lines.extend(f"- {w}" for w in warnings)
        lines.append("")
    lines.extend(
        [
            "## 填入 docs/install-matrix.md 的一行",
            "",
            "| 日期 | 环境 | 变体 | torch / spconv / PyG | UniRig commit | install.sh | smoke.sh |",
            "|---|---|---|---|---|---|---|",
            f"| {datetime.now(UTC).strftime('%Y-%m-%d')} | {gpu_text} / CUDA {nv.get('cuda_version') or '?'} / WSL2={'yes' if system.get('is_wsl') else 'no'} "
            f"| {info.get('torch_variant', '?')} | {pkg.get('torch') or '?'} / {pkg.get('spconv') or '?'} / "
            f"{pkg.get('torch_scatter') or '?'} | {commit[:12] if commit != '未安装' else '?'} | 见命令结果 | 见命令结果 |",
            "",
            "## 原始 doctor JSON",
            "",
            "```json",
            json.dumps(doctor, ensure_ascii=False, indent=2),
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect UniRigFlow GPU validation environment info")
    parser.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    parser.add_argument("--output", help="also write the report to this path")
    args = parser.parse_args(argv)
    try:
        settings = settings_from_env()
    except (ValueError, OSError) as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2
    info = collect_environment(settings)
    text = json.dumps(info, ensure_ascii=False, indent=2) if args.json else render_markdown(info)
    print(text)
    if args.output:
        out = Path(args.output).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(f"[collect_env] 已写入: {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
