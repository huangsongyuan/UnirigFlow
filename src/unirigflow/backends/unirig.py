"""UniRig backend adapter (M0 stub, completed in M1).

The real adapter runs UniRig in its own venv as a subprocess, pinned to a fixed
upstream commit. In M0 the backend reports a precise BACKEND_MISSING so the
server still starts and every other tool stays usable.
"""

from __future__ import annotations

import os
import platform

from ..config import Settings
from ..errors import ToolError

UNIRIG_REPO_URL = "https://github.com/VAST-AI-Research/UniRig.git"
# Pinned in M1 together with fetch_weights.py; never track a moving branch.
UNIRIG_COMMIT: str | None = None
HUGGINGFACE_REPO: str | None = None  # set in M1 after checking the model card


def backend_status(settings: Settings) -> dict[str, object]:
    return {
        "python": str(settings.unirig_python),
        "python_exists": settings.unirig_python.is_file(),
        "repo": str(settings.unirig_repo),
        "repo_exists": (settings.unirig_repo / ".git").exists(),
    }


def gpu_hint() -> str | None:
    if platform.system() == "Darwin":
        return "macOS 无 NVIDIA CUDA：绑定推理需在 Linux 或 WSL2 + NVIDIA GPU 上运行；本机仍可使用 postprocess_rig / inspect_rig"
    if platform.machine().lower() in {"arm64", "aarch64"} and platform.system() == "Windows":
        return "Windows on ARM 不支持 CUDA：请在 WSL2 + NVIDIA GPU 上运行"
    return None


def ensure_ready(settings: Settings) -> None:
    """Raise a precise ToolError unless the UniRig backend can be invoked."""
    status = backend_status(settings)
    if not status["python_exists"] or not status["repo_exists"]:
        raise ToolError(
            "BACKEND_MISSING",
            "UniRig 推理后端尚未安装",
            hint=(
                "M1 将提供 install.sh 自动安装（Linux/WSL2 + NVIDIA CUDA）与 scripts/fetch_weights.py；"
                + (gpu_hint() or "安装后重试")
            ),
            extra={"backend": status, "os": os.name},
        )
    raise ToolError(
        "BACKEND_MISSING",
        "UniRig 推理后端适配器将在 M1 接入",
        hint="本构建为 M0 骨架，仅 postprocess_rig / inspect_rig 可用",
    )
