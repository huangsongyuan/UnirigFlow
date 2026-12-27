"""UniRig backend adapter pinned to one upstream commit.

All heavy work happens in subprocesses using the separate UniRig venv
(`settings.unirig_python`), with argv lists, a minimal environment, offline
HuggingFace cache flags, the overall `settings.rig_timeout` budget and
cooperative cancellation. Nothing here downloads from the network.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import ToolError
from ..maintenance import prune_files
from ..safety import minimal_env, run_process, tail_text
from ..weights import (
    HUGGINGFACE_REPO,
    HUGGINGFACE_REVISION,
    OPT_REPO,
    OPT_REVISION,
    UNIRIG_COMMIT,
    UNIRIG_REPO_URL,
    missing_weights,
)

__all__ = [
    "HUGGINGFACE_REPO",
    "HUGGINGFACE_REVISION",
    "OPT_REPO",
    "OPT_REVISION",
    "UNIRIG_COMMIT",
    "UNIRIG_REPO_URL",
    "RunPlan",
    "Stage",
    "backend_status",
    "ensure_ready",
    "gpu_hint",
    "gpu_status",
    "installed_commit",
    "plan_run",
    "run_rig",
]

_EXTRACT_SUFFIXES = "glb,gltf,obj,fbx,FBX"
_SKIN_BACKENDS = ("pyrender", "open3d")
_CONFIG_DIR = Path(__file__).resolve().parent.parent / "unirig_configs"
_RUNNER = Path(__file__).resolve().with_name("run_unirig.py")


# ---------------------------------------------------------------------------
# Environment / readiness
# ---------------------------------------------------------------------------
def gpu_status() -> dict[str, Any]:
    """Probe for a usable NVIDIA CUDA environment without touching the network."""
    system = platform.system()
    if system == "Darwin":
        return {
            "available": False,
            "detail": None,
            "reason": "macOS 无 NVIDIA CUDA：绑定推理需在 Linux 或 WSL2 + NVIDIA GPU 上运行",
        }
    if system == "Windows":
        return {
            "available": False,
            "detail": None,
            "reason": "Windows 原生不支持 UniRig CUDA 后端：请在 WSL2 + NVIDIA GPU 上运行",
        }
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {
            "available": False,
            "detail": None,
            "reason": "未找到 nvidia-smi：需要 Linux 或 WSL2 + NVIDIA GPU 驱动",
        }
    try:
        completed = run_process([exe, "-L"], timeout=15)
    except ToolError as exc:
        return {"available": False, "detail": None, "reason": f"nvidia-smi 无法运行: {exc.message}"}
    lines = [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]
    if completed.returncode != 0 or not lines:
        detail = _first_line(completed.stderr) or _first_line(completed.stdout)
        reason = "nvidia-smi 未检测到可用的 NVIDIA GPU" + (f": {detail}" if detail else "")
        return {"available": False, "detail": None, "reason": reason}
    return {"available": True, "detail": "; ".join(lines), "reason": None}


def _first_line(text: str | None) -> str | None:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return None


def gpu_hint() -> str | None:
    """Static platform hint (kept for callers that only need a message)."""
    system = platform.system()
    if system == "Darwin":
        return "macOS 无 NVIDIA CUDA：绑定推理需在 Linux 或 WSL2 + NVIDIA GPU 上运行；本机仍可使用 postprocess_rig / inspect_rig"
    if system == "Windows":
        return "Windows 原生不支持 UniRig CUDA 后端：请在 WSL2 + NVIDIA GPU 上运行；本机仍可使用 postprocess_rig / inspect_rig"
    return None


def commit_marker_path(settings: Settings) -> Path:
    return settings.data_dir / "unirig" / "commit.txt"


def installed_commit(settings: Settings) -> str | None:
    try:
        value = commit_marker_path(settings).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def commit_ok(settings: Settings) -> bool:
    return installed_commit(settings) == UNIRIG_COMMIT


def backend_status(settings: Settings) -> dict[str, Any]:
    missing = missing_weights(settings)
    return {
        "python": str(settings.unirig_python),
        "python_exists": settings.unirig_python.is_file(),
        "repo": str(settings.unirig_repo),
        "repo_exists": (settings.unirig_repo / ".git").exists(),
        "commit_pinned": UNIRIG_COMMIT,
        "commit_installed": installed_commit(settings),
        "commit_ok": commit_ok(settings),
        "weights_dir": str(settings.models_dir),
        "weights_missing": [entry.key for entry in missing],
        "weights_present": not missing,
    }


def ensure_ready(settings: Settings) -> None:
    """Raise a precise ToolError unless the pinned backend + weights are usable."""
    gpu = gpu_status()
    if not gpu["available"]:
        raise ToolError(
            "GPU_UNAVAILABLE",
            "未检测到可用的 NVIDIA CUDA GPU",
            hint=f"{gpu['reason']}；postprocess_rig / inspect_rig 仍可使用",
            extra={"gpu": gpu, "os": os.name},
        )

    status = backend_status(settings)
    if not status["python_exists"] or not status["repo_exists"]:
        raise ToolError(
            "BACKEND_MISSING",
            "UniRig 推理后端尚未安装",
            hint=(
                "在 Linux/WSL2 + NVIDIA GPU 上重新运行 ./install.sh（会创建 UniRig 独立 venv、"
                "安装匹配 CUDA 的 torch/spconv/PyG 依赖并克隆固定 commit）"
            ),
            extra={"backend": status, "os": os.name},
        )
    if not status["commit_ok"]:
        raise ToolError(
            "BACKEND_MISSING",
            "UniRig 源码版本与固定 commit 不一致",
            hint=f"重新运行 ./install.sh 以 checkout 固定 commit {UNIRIG_COMMIT[:12]}（或核对 {commit_marker_path(settings)}）",
            extra={"backend": status},
        )
    missing = missing_weights(settings)
    if missing:
        names = ", ".join(entry.filename for entry in missing)
        raise ToolError(
            "BACKEND_MISSING",
            f"UniRig 模型权重缺失（{len(missing)} 个文件）",
            hint=(
                f"运行 .venv/bin/python scripts/fetch_weights.py --yes 下载固定 revision 并校验 sha256；缺失: {names}"
            ),
            extra={"backend": status, "missing_weights": [entry.filename for entry in missing]},
        )


# ---------------------------------------------------------------------------
# Deterministic command plan (pure; easy to unit test without a GPU)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Stage:
    name: str
    argv: list[str]
    expected_output: Path | None


@dataclass(frozen=True)
class RunPlan:
    stages: list[Stage]
    generated_configs: dict[Path, str]
    run_dir: Path
    npz_dir: Path
    input_copy: Path
    rel_input: str
    rel_skeleton: str
    rel_skin: str
    output_glb: Path
    timestamp: str
    skin_backend: str
    log_dir: Path


def resolve_skin_backend(value: str | None = None) -> str:
    raw = (value if value is not None else os.environ.get("UNIRIGFLOW_SKIN_BACKEND") or "pyrender").strip().lower()
    if raw not in _SKIN_BACKENDS:
        raise ToolError(
            "INPUT_INVALID",
            f"UNIRIGFLOW_SKIN_BACKEND 无效: {raw!r}",
            hint="允许值: pyrender（上游默认，需要 EGL/OpenGL）或 open3d（无头环境备选）",
        )
    return raw


def _template(name: str) -> str:
    return (_CONFIG_DIR / name).read_text(encoding="utf-8")


def _strip_suffix(rel: str) -> str:
    return rel.rsplit(".", 1)[0] if "." in rel.rsplit("/", 1)[-1] else rel


def plan_run(
    settings: Settings,
    *,
    input_model: Path,
    output_glb: Path,
    run_dir: Path,
    seed: int,
    timestamp: str,
    skin_backend: str = "pyrender",
) -> RunPlan:
    """Build every subprocess argv and generated config for one rigging run.

    `run_dir` lives inside the UniRig checkout (`.unirigflow/<run_id>`) because
    upstream `extract.py`/writer derive npz paths from the input path relative to
    the repo cwd and reject/behave badly with `..`.
    """
    if skin_backend not in _SKIN_BACKENDS:
        raise ToolError("INPUT_INVALID", f"skin_backend 无效: {skin_backend!r}", hint="允许: pyrender, open3d")
    repo = settings.unirig_repo.resolve()
    run_dir = Path(run_dir).resolve()
    try:
        run_dir.relative_to(repo)
    except ValueError as exc:
        raise ToolError("INTERNAL", f"临时目录必须位于 UniRig 仓库内: {run_dir}") from exc

    npz_dir = run_dir / "npz"
    input_suffix = input_model.suffix.lower() or ".glb"
    input_copy = run_dir / "input" / f"input{input_suffix}"
    skeleton_fbx = run_dir / "out" / "skeleton.fbx"
    skin_fbx = run_dir / "out" / "skin.fbx"
    rel_input = input_copy.relative_to(repo).as_posix()
    rel_skeleton = skeleton_fbx.relative_to(repo).as_posix()
    rel_skin = skin_fbx.relative_to(repo).as_posix()

    config_dir = run_dir / "configs"
    ar_model_yaml = config_dir / "ar_model.yaml"
    skeleton_task_yaml = config_dir / "skeleton_task.yaml"
    skin_transform_yaml = config_dir / "skin_transform.yaml"
    skin_task_yaml = config_dir / "skin_task.yaml"

    generated = {
        ar_model_yaml: _template("unirig_ar_350m_sdpa.yaml"),
        skeleton_task_yaml: _template("skeleton_task.yaml").replace(
            "__AR_MODEL_YAML__", json.dumps(str(ar_model_yaml))
        ),
        skin_transform_yaml: _template("skin_transform.yaml").replace("__SKIN_BACKEND__", skin_backend),
        skin_task_yaml: _template("skin_task.yaml").replace(
            "__SKIN_TRANSFORM_YAML__", json.dumps(str(skin_transform_yaml))
        ),
    }

    python = str(settings.unirig_python)

    def extract_argv(rel_file: str) -> list[str]:
        return [
            python,
            "-m",
            "src.data.extract",
            "--config=configs/data/quick_inference.yaml",
            f"--require_suffix={_EXTRACT_SUFFIXES}",
            "--faces_target_count=50000",
            "--force_override=true",
            "--num_runs=1",
            "--id=0",
            f"--time={timestamp}",
            f"--input={rel_file}",
            f"--output_dir={npz_dir}",
        ]

    def predict_argv(task_yaml: Path, rel_in: str, rel_out: str, *, data_name: str | None = None) -> list[str]:
        argv = [
            python,
            str(_RUNNER),
            f"--task={task_yaml}",
            f"--seed={seed}",
            f"--input={rel_in}",
            f"--output={rel_out}",
            f"--npz_dir={npz_dir}",
        ]
        if data_name:
            argv.append(f"--data_name={data_name}")
        return argv

    stages = [
        Stage(
            "extract_mesh",
            extract_argv(rel_input),
            npz_dir / _strip_suffix(rel_input) / "raw_data.npz",
        ),
        Stage("predict_skeleton", predict_argv(skeleton_task_yaml, rel_input, rel_skeleton), skeleton_fbx),
        Stage(
            "extract_skeleton",
            extract_argv(rel_skeleton),
            npz_dir / _strip_suffix(rel_skeleton) / "raw_data.npz",
        ),
        Stage(
            "predict_skin",
            predict_argv(skin_task_yaml, rel_skeleton, rel_skin, data_name="raw_data.npz"),
            skin_fbx,
        ),
        Stage(
            "merge",
            [
                python,
                "-m",
                "src.inference.merge",
                f"--require_suffix={_EXTRACT_SUFFIXES}",
                "--num_runs=1",
                "--id=0",
                f"--source={rel_skin}",
                f"--target={rel_input}",
                f"--output={Path(output_glb)}",
            ],
            Path(output_glb),
        ),
    ]
    return RunPlan(
        stages=stages,
        generated_configs=generated,
        run_dir=run_dir,
        npz_dir=npz_dir,
        input_copy=input_copy,
        rel_input=rel_input,
        rel_skeleton=rel_skeleton,
        rel_skin=rel_skin,
        output_glb=Path(output_glb),
        timestamp=timestamp,
        skin_backend=skin_backend,
        log_dir=run_dir / "logs",
    )


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------
def _failure_hint(log: str) -> str:
    low = log.lower()
    if "out of memory" in low or "cuda oom" in low:
        return "显存不足：关闭其他占用 GPU 的程序，或减少输入模型面数/使用更小的模型；建议 8 GB 以上显存"
    if "spconv" in low or "torch_scatter" in low or "torch_cluster" in low or "cumm" in low:
        return "CUDA 依赖不完整或与 torch 不匹配：重新运行 ./install.sh 安装匹配驱动的 torch/spconv/PyG wheel"
    if "flash_attn" in low or "flash-attn" in low:
        return "flash-attn 不可用：默认应走内置兼容实现；若仍失败可运行 ./install.sh --with-flash-attn（需要 nvcc）"
    if "offline" in low or "huggingface" in low or "localentrynotfound" in low or "failed to download" in low:
        return "离线权重缓存不完整：运行 .venv/bin/python scripts/fetch_weights.py --yes 重新拉取并校验"
    if "cuda" in low and ("driver" in low or "no kernel image" in low or "not compiled" in low or "device" in low):
        return "CUDA/驱动/torch 不匹配：确认 nvidia-smi 正常（WSL2 需 GPU 透传），必要时重新运行 ./install.sh"
    return "查看 log_tail 或日志文件；也可在 UniRig 仓库目录使用相同参数手动重跑定位"


def _write_log(log_path: Path, parts: list[str]) -> None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("\n".join(parts), encoding="utf-8")
    except OSError:
        pass


def run_rig(
    settings: Settings,
    *,
    input_model: Path,
    output_tmp: Path,
    seed: int = 0,
    cancel_event: threading.Event | None = None,
    progress: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """Run the five pinned UniRig stages. Writes the merged GLB to `output_tmp`.

    *progress(fraction, message)* is called from this thread as stages start, finish and
    tick (heartbeat) while a stage is running.
    """
    ensure_ready(settings)

    def emit(fraction: float, message: str) -> None:
        if progress is not None:
            with contextlib.suppress(Exception):
                progress(max(0.0, min(1.0, fraction)), message)
    started = time.monotonic()
    run_id = uuid.uuid4().hex[:12]
    timestamp = time.strftime("%Y_%m_%d_%H_%M_%S") + "_" + run_id
    repo = settings.unirig_repo.resolve()
    scratch_root = repo / ".unirigflow"
    run_dir = scratch_root / run_id
    plan = plan_run(
        settings,
        input_model=input_model,
        output_glb=Path(output_tmp).resolve(),
        run_dir=run_dir,
        seed=seed,
        timestamp=timestamp,
        skin_backend=resolve_skin_backend(),
    )
    log_path = settings.logs_dir / f"rig-{timestamp}.log"
    log_parts: list[str] = [f"[unirigflow] run_id={run_id} input={input_model} seed={seed} backend={plan.skin_backend}"]
    warnings: list[str] = []
    env = minimal_env(
        {
            "HF_HOME": str(settings.hf_home),
            "HF_HUB_CACHE": str(settings.hf_home / "hub"),
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONUNBUFFERED": "1",
        }
    )

    def append_log(title: str, text: str) -> None:
        if text:
            log_parts.append(f"--- {title} ---\n{text.rstrip()}")
        _write_log(log_path, log_parts)

    try:
        # Materialise the scratch input + generated configs inside the repo.
        plan.input_copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(input_model, plan.input_copy)
        for path, content in plan.generated_configs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        deadline = started + settings.rig_timeout
        total_stages = max(1, len(plan.stages))
        emit(0.05, f"UniRig 准备完成（{total_stages} 阶段）")
        for index, stage in enumerate(plan.stages):
            stage_base = 0.05 + 0.9 * index / total_stages
            emit(stage_base, f"UniRig 阶段 {index + 1}/{total_stages}: {stage.name}")
            if cancel_event is not None and cancel_event.is_set():
                raise ToolError("CANCELLED", "任务已取消", extra={"stage": stage.name, "log_path": str(log_path)})
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                log_tail = tail_text("\n".join(log_parts), 8000)
                raise ToolError(
                    "TIMEOUT",
                    f"UniRig 推理超时（总预算 {settings.rig_timeout:.0f}s，阶段 {stage.name}）",
                    hint="可调大 UNIRIGFLOW_RIG_TIMEOUT；日志见 log_path",
                    log_tail=log_tail,
                    extra={"stage": stage.name, "log_path": str(log_path)},
                )
            log_parts.append(f"$ {' '.join(stage.argv)}")
            _write_log(log_path, log_parts)
            try:
                def on_tick(elapsed: float, _idx: int = index, _name: str = stage.name, _base: float = stage_base) -> None:
                    within = min(0.5, elapsed / 120.0)
                    emit(
                        _base + 0.9 * within / total_stages,
                        f"UniRig 阶段 {_idx + 1}/{total_stages} {_name} 运行中（{elapsed:.0f}s）",
                    )

                completed = run_process(
                    stage.argv,
                    timeout=remaining,
                    cwd=repo,
                    env=env,
                    cancel_event=cancel_event,
                    log_limit=8000,
                    on_tick=on_tick if progress is not None else None,
                )
            except ToolError as exc:
                if exc.log_tail:
                    log_parts.append(exc.log_tail)
                    _write_log(log_path, log_parts)
                combined_tail = tail_text("\n".join(log_parts), 8000)
                if exc.code == "CANCELLED":
                    raise ToolError(
                        "CANCELLED",
                        f"任务已取消（阶段 {stage.name}）",
                        hint=f"日志: {log_path}",
                        log_tail=combined_tail,
                        extra={"stage": stage.name, "log_path": str(log_path)},
                    ) from exc
                if exc.code == "TIMEOUT":
                    raise ToolError(
                        "TIMEOUT",
                        f"UniRig 阶段 {stage.name} 超时（总预算 {settings.rig_timeout:.0f}s）",
                        hint="可调大 UNIRIGFLOW_RIG_TIMEOUT；或检查 GPU/驱动是否正常",
                        log_tail=combined_tail,
                        extra={"stage": stage.name, "log_path": str(log_path)},
                    ) from exc
                if exc.code == "BACKEND_MISSING":
                    raise ToolError(
                        "BACKEND_MISSING",
                        exc.message,
                        hint=exc.hint,
                        log_tail=combined_tail,
                        extra={**exc.extra, "stage": stage.name, "log_path": str(log_path)},
                    ) from exc
                raise
            stage_log = (completed.stdout or "") + ("\n" + completed.stderr if completed.stderr else "")
            log_parts.append(stage_log.rstrip())
            _write_log(log_path, log_parts)
            if completed.returncode != 0:
                combined = "\n".join(log_parts)
                raise ToolError(
                    "PROCESS_FAILED",
                    f"UniRig 阶段 {stage.name} 失败（退出码 {completed.returncode}）",
                    hint=_failure_hint(stage_log or combined) + f"；日志: {log_path}",
                    log_tail=tail_text(combined, 8000),
                    extra={
                        "stage": stage.name,
                        "returncode": completed.returncode,
                        "log_path": str(log_path),
                    },
                )
            if stage.expected_output is not None:
                out = stage.expected_output
                if not out.is_file() or out.stat().st_size == 0:
                    combined = "\n".join(log_parts)
                    warnings.append(f"阶段 {stage.name} 未生成预期文件: {out.name}")
                    raise ToolError(
                        "PROCESS_FAILED",
                        f"UniRig 阶段 {stage.name} 未生成预期输出: {out.name}",
                        hint="上游进程返回 0 但输出缺失，通常是上游捕获并吞掉了内部异常；请查看日志定位"
                        + f"；日志: {log_path}",
                        log_tail=tail_text(combined, 8000),
                        extra={"stage": stage.name, "log_path": str(log_path)},
                    )
            emit(
                0.05 + 0.9 * (index + 1) / total_stages,
                f"UniRig 阶段 {index + 1}/{total_stages} 完成: {stage.name}",
            )
        duration = round(time.monotonic() - started, 2)
        log_parts.append(f"[unirigflow] done in {duration}s")
        _write_log(log_path, log_parts)
        emit(0.96, "UniRig 推理完成，写入输出")
        full_log = "\n".join(log_parts)
        return {
            "log_tail": tail_text(full_log, 4000),
            "log_path": str(log_path),
            "duration_s": duration,
            "warnings": warnings,
            "skin_backend": plan.skin_backend,
            "run_id": run_id,
        }
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)
        with contextlib.suppress(OSError):
            scratch_root.rmdir()
        _write_log(log_path, log_parts)
        prune_files(
            settings.logs_dir,
            patterns=("rig-*.log",),
            max_files=settings.log_max_files,
            max_age_days=settings.log_max_age_days,
            keep=(log_path,),
        )
