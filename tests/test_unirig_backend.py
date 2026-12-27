"""Unit tests for the pinned UniRig backend (no GPU, no UniRig checkout needed)."""

from __future__ import annotations

import json
import subprocess
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from unirigflow.backends import unirig
from unirigflow.errors import ToolError
from unirigflow.tools import rig as rig_tool
from unirigflow.weights import SKELETON_WEIGHTS, WeightFile


def _gpu_available() -> dict:
    return {"available": True, "detail": "GPU 0: fake", "reason": None}


def _install_fake_backend(settings) -> None:
    settings.unirig_python.parent.mkdir(parents=True, exist_ok=True)
    settings.unirig_python.write_text("#!/bin/sh\n", encoding="utf-8")
    (settings.unirig_repo / ".git").mkdir(parents=True, exist_ok=True)
    marker = unirig.commit_marker_path(settings)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(unirig.UNIRIG_COMMIT + "\n", encoding="utf-8")


def _ready(settings, monkeypatch) -> None:
    monkeypatch.setattr(unirig, "gpu_status", _gpu_available)
    monkeypatch.setattr(unirig, "missing_weights", lambda _settings: [])


# ---------------------------------------------------------------------------
# GPU probe
# ---------------------------------------------------------------------------
def test_gpu_status_macos_and_windows(monkeypatch):
    monkeypatch.setattr(unirig.platform, "system", lambda: "Darwin")
    result = unirig.gpu_status()
    assert result["available"] is False and "macOS" in result["reason"]

    monkeypatch.setattr(unirig.platform, "system", lambda: "Windows")
    result = unirig.gpu_status()
    assert result["available"] is False and "WSL2" in result["reason"]


def test_gpu_status_without_nvidia_smi(monkeypatch):
    monkeypatch.setattr(unirig.platform, "system", lambda: "Linux")
    monkeypatch.setattr(unirig.shutil, "which", lambda name: None)
    result = unirig.gpu_status()
    assert result["available"] is False
    assert "nvidia-smi" in result["reason"]
    assert unirig.gpu_hint() is None


def test_gpu_status_parses_nvidia_smi(monkeypatch):
    monkeypatch.setattr(unirig.platform, "system", lambda: "Linux")
    monkeypatch.setattr(unirig.shutil, "which", lambda name: "/usr/bin/nvidia-smi")
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "GPU 0: NVIDIA RTX 4090 (24564 MiB)\nGPU 1: NVIDIA RTX 4090\n", "")

    monkeypatch.setattr(unirig, "run_process", fake_run)
    result = unirig.gpu_status()
    assert result["available"] is True
    assert result["reason"] is None
    assert "RTX 4090" in result["detail"]
    assert result["detail"].count("RTX 4090") == 2
    assert calls[0][0] == ["/usr/bin/nvidia-smi", "-L"]


def test_gpu_status_reports_failure(monkeypatch):
    monkeypatch.setattr(unirig.platform, "system", lambda: "Linux")
    monkeypatch.setattr(unirig.shutil, "which", lambda name: "/usr/bin/nvidia-smi")
    monkeypatch.setattr(
        unirig,
        "run_process",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "NVIDIA-SMI has failed: driver mismatch\n"),
    )
    result = unirig.gpu_status()
    assert result["available"] is False
    assert "driver mismatch" in result["reason"]

    monkeypatch.setattr(
        unirig,
        "run_process",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""),
    )
    assert unirig.gpu_status()["available"] is False

    def broken(argv, **kw):
        raise ToolError("BACKEND_MISSING", "无法启动进程 nvidia-smi")

    monkeypatch.setattr(unirig, "run_process", broken)
    result = unirig.gpu_status()
    assert result["available"] is False and "无法运行" in result["reason"]


# ---------------------------------------------------------------------------
# Readiness / status
# ---------------------------------------------------------------------------
def test_backend_status_reports_each_piece(settings):
    status = unirig.backend_status(settings)
    assert status["python"] == str(settings.unirig_python)
    assert status["python_exists"] is False
    assert status["repo"] == str(settings.unirig_repo)
    assert status["repo_exists"] is False
    assert status["commit_pinned"] == unirig.UNIRIG_COMMIT
    assert status["commit_installed"] is None
    assert status["commit_ok"] is False
    assert status["weights_dir"] == str(settings.models_dir)
    assert status["weights_present"] is False
    assert status["weights_missing"] == [entry.key for entry in unirig.missing_weights(settings)]

    _install_fake_backend(settings)
    status = unirig.backend_status(settings)
    assert status["python_exists"] is True
    assert status["repo_exists"] is True
    assert status["commit_installed"] == unirig.UNIRIG_COMMIT
    assert status["commit_ok"] is True


def test_ensure_ready_prefers_gpu_error(settings, monkeypatch):
    monkeypatch.setattr(
        unirig,
        "gpu_status",
        lambda: {"available": False, "detail": None, "reason": "测试 GPU 不可用"},
    )
    with pytest.raises(ToolError) as exc:
        unirig.ensure_ready(settings)
    assert exc.value.code == "GPU_UNAVAILABLE"
    assert "测试 GPU 不可用" in exc.value.hint
    assert exc.value.extra["gpu"]["reason"] == "测试 GPU 不可用"


def test_ensure_ready_requires_python_and_repo(settings, monkeypatch):
    monkeypatch.setattr(unirig, "gpu_status", _gpu_available)
    with pytest.raises(ToolError) as exc:
        unirig.ensure_ready(settings)
    assert exc.value.code == "BACKEND_MISSING"
    assert "尚未安装" in exc.value.message
    assert exc.value.extra["backend"]["python_exists"] is False

    settings.unirig_python.parent.mkdir(parents=True, exist_ok=True)
    settings.unirig_python.write_text("fake", encoding="utf-8")
    with pytest.raises(ToolError) as exc:
        unirig.ensure_ready(settings)
    assert exc.value.code == "BACKEND_MISSING"
    assert exc.value.extra["backend"]["python_exists"] is True
    assert exc.value.extra["backend"]["repo_exists"] is False


@pytest.mark.parametrize("marker", [None, "", "0" * 40])
def test_ensure_ready_requires_pinned_commit(settings, monkeypatch, marker):
    _install_fake_backend(settings)
    marker_path = unirig.commit_marker_path(settings)
    if marker is None:
        marker_path.unlink()
    else:
        marker_path.write_text(marker, encoding="utf-8")
    monkeypatch.setattr(unirig, "gpu_status", _gpu_available)
    with pytest.raises(ToolError) as exc:
        unirig.ensure_ready(settings)
    assert exc.value.code == "BACKEND_MISSING"
    assert "固定 commit" in exc.value.message
    assert unirig.UNIRIG_COMMIT[:12] in exc.value.hint


def test_ensure_ready_requires_weights(settings, monkeypatch):
    _install_fake_backend(settings)
    monkeypatch.setattr(unirig, "gpu_status", _gpu_available)
    missing = [
        SKELETON_WEIGHTS,
        WeightFile(
            repo_id="x/y",
            revision="r",
            filename="other/model.ckpt",
            size=1,
            sha256="0" * 64,
            label="other",
        ),
    ]
    monkeypatch.setattr(unirig, "missing_weights", lambda _settings: missing)
    with pytest.raises(ToolError) as exc:
        unirig.ensure_ready(settings)
    assert exc.value.code == "BACKEND_MISSING"
    assert "2 个文件" in exc.value.message
    assert "fetch_weights.py --yes" in exc.value.hint
    assert "skeleton/articulation-xl_quantization_256/model.ckpt" in exc.value.hint
    assert exc.value.extra["missing_weights"] == [entry.filename for entry in missing]


def test_ensure_ready_passes_when_everything_is_present(settings, monkeypatch):
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    monkeypatch.setenv("UNIRIGFLOW_SKIN_BACKEND", "invalid-but-unrelated")
    unirig.ensure_ready(settings)


def test_commit_ok_reads_marker(settings):
    assert unirig.installed_commit(settings) is None
    unirig.commit_marker_path(settings).parent.mkdir(parents=True, exist_ok=True)
    unirig.commit_marker_path(settings).write_text(unirig.UNIRIG_COMMIT + "\n", encoding="utf-8")
    assert unirig.commit_ok(settings) is True


# ---------------------------------------------------------------------------
# Skin backend selection + command plan
# ---------------------------------------------------------------------------
def test_resolve_skin_backend(monkeypatch):
    monkeypatch.delenv("UNIRIGFLOW_SKIN_BACKEND", raising=False)
    assert unirig.resolve_skin_backend() == "pyrender"
    assert unirig.resolve_skin_backend("Open3D") == "open3d"
    monkeypatch.setenv("UNIRIGFLOW_SKIN_BACKEND", " open3d ")
    assert unirig.resolve_skin_backend() == "open3d"
    with pytest.raises(ToolError) as exc:
        unirig.resolve_skin_backend("pytorch3d")
    assert exc.value.code == "INPUT_INVALID"
    monkeypatch.setenv("UNIRIGFLOW_SKIN_BACKEND", "bogus")
    with pytest.raises(ToolError) as exc:
        unirig.resolve_skin_backend()
    assert exc.value.code == "INPUT_INVALID"


def test_strip_suffix_matches_upstream():
    assert unirig._strip_suffix(".unirigflow/run1/input/input.glb") == ".unirigflow/run1/input/input"
    assert unirig._strip_suffix(".unirigflow/run1/out/skeleton.fbx") == ".unirigflow/run1/out/skeleton"
    assert unirig._strip_suffix("no_extension") == "no_extension"
    assert unirig._strip_suffix("dir.with.dot/file") == "dir.with.dot/file"


def _plan(settings, monkeypatch, *, skin_backend="pyrender", seed=7):
    repo = settings.unirig_repo
    repo.mkdir(parents=True, exist_ok=True)
    input_model = settings.workspace / "hero.GLB"
    input_model.parent.mkdir(parents=True, exist_ok=True)
    input_model.write_bytes(b"glTF-input")
    output_glb = settings.workspace / "out" / "hero_rigged.glb"
    return unirig.plan_run(
        settings,
        input_model=input_model,
        output_glb=output_glb,
        run_dir=repo / ".unirigflow" / "run1",
        seed=seed,
        timestamp="2026_01_01_00_00_00_run1",
        skin_backend=skin_backend,
    )


def _opt(argv: list[str], name: str) -> str:
    prefix = name + "="
    for item in argv:
        if item.startswith(prefix):
            return item[len(prefix) :]
    raise AssertionError(f"missing {name} in {argv}")


def test_plan_run_builds_five_pinned_stages(settings, monkeypatch):
    plan = _plan(settings, monkeypatch, skin_backend="open3d", seed=11)
    repo = settings.unirig_repo.resolve()
    run_dir = (repo / ".unirigflow" / "run1").resolve()

    assert [stage.name for stage in plan.stages] == [
        "extract_mesh",
        "predict_skeleton",
        "extract_skeleton",
        "predict_skin",
        "merge",
    ]
    assert plan.input_copy == run_dir / "input" / "input.glb"
    assert plan.rel_input == ".unirigflow/run1/input/input.glb"
    assert plan.rel_skeleton == ".unirigflow/run1/out/skeleton.fbx"
    assert plan.rel_skin == ".unirigflow/run1/out/skin.fbx"
    assert plan.npz_dir == run_dir / "npz"

    python = str(settings.unirig_python)
    extract_mesh, predict_skeleton, extract_skeleton, predict_skin, merge = plan.stages

    # Stage 1/3: upstream extract with repo-relative input.
    for stage, rel_file in ((extract_mesh, plan.rel_input), (extract_skeleton, plan.rel_skeleton)):
        argv = stage.argv
        assert argv[:3] == [python, "-m", "src.data.extract"]
        assert "--config=configs/data/quick_inference.yaml" in argv
        assert "--require_suffix=glb,gltf,obj,fbx,FBX" in argv
        assert "--faces_target_count=50000" in argv
        assert "--force_override=true" in argv
        assert "--num_runs=1" in argv and "--id=0" in argv
        assert "--time=2026_01_01_00_00_00_run1" in argv
        assert _opt(argv, "--input") == rel_file
        assert not Path(rel_file).is_absolute() and ".." not in rel_file.split("/")
        assert _opt(argv, "--output_dir") == str(plan.npz_dir)
        assert stage.expected_output == plan.npz_dir / unirig._strip_suffix(rel_file) / "raw_data.npz"

    # Stage 2: skeleton prediction via wrapper runner, no --data_name override.
    argv = predict_skeleton.argv
    assert argv[:2] == [python, str(unirig._RUNNER)]
    assert _opt(argv, "--task") == str(run_dir / "configs" / "skeleton_task.yaml")
    assert _opt(argv, "--seed") == "11"
    assert _opt(argv, "--input") == plan.rel_input
    assert _opt(argv, "--output") == plan.rel_skeleton
    assert _opt(argv, "--npz_dir") == str(plan.npz_dir)
    assert not any(a.startswith("--data_name") for a in argv)
    assert predict_skeleton.expected_output == run_dir / "out" / "skeleton.fbx"

    # Stage 4: skin prediction consumes the extracted skeleton npz.
    argv = predict_skin.argv
    assert argv[:2] == [python, str(unirig._RUNNER)]
    assert _opt(argv, "--task") == str(run_dir / "configs" / "skin_task.yaml")
    assert _opt(argv, "--input") == plan.rel_skeleton
    assert _opt(argv, "--output") == plan.rel_skin
    assert _opt(argv, "--npz_dir") == str(plan.npz_dir)
    assert _opt(argv, "--data_name") == "raw_data.npz"
    assert predict_skin.expected_output == run_dir / "out" / "skin.fbx"

    # Stage 5: merge skin into the original input, writing the absolute tmp file.
    argv = merge.argv
    assert argv[:3] == [python, "-m", "src.inference.merge"]
    assert "--require_suffix=glb,gltf,obj,fbx,FBX" in argv
    assert "--num_runs=1" in argv and "--id=0" in argv
    assert _opt(argv, "--source") == plan.rel_skin
    assert _opt(argv, "--target") == plan.rel_input
    assert _opt(argv, "--output") == str(plan.output_glb)
    assert Path(_opt(argv, "--output")).is_absolute()
    assert merge.expected_output == plan.output_glb
    assert plan.skin_backend == "open3d"


def test_plan_run_generates_configs(settings, monkeypatch):
    plan = _plan(settings, monkeypatch, skin_backend="open3d")
    run_dir = (settings.unirig_repo.resolve() / ".unirigflow" / "run1").resolve()
    configs = {path.name: text for path, text in plan.generated_configs.items()}
    assert set(configs) == {"ar_model.yaml", "skeleton_task.yaml", "skin_transform.yaml", "skin_task.yaml"}
    assert all(path.parent == run_dir / "configs" for path in plan.generated_configs)

    # AR model uses SDPA so flash-attn is optional.
    assert "_attn_implementation: sdpa" in configs["ar_model.yaml"]
    assert "facebook/opt-350m" in configs["ar_model.yaml"]

    ar_ref = json.dumps(str(run_dir / "configs" / "ar_model.yaml"))
    assert "__AR_MODEL_YAML__" not in configs["skeleton_task.yaml"]
    assert f"model: {ar_ref}" in configs["skeleton_task.yaml"]
    assert "resume_from_checkpoint: experiments/skeleton/articulation-xl_quantization_256/model.ckpt" in configs["skeleton_task.yaml"]

    assert "backend: open3d" in configs["skin_transform.yaml"]
    assert "__SKIN_BACKEND__" not in configs["skin_transform.yaml"]

    transform_ref = json.dumps(str(run_dir / "configs" / "skin_transform.yaml"))
    assert "__SKIN_TRANSFORM_YAML__" not in configs["skin_task.yaml"]
    assert f"transform: {transform_ref}" in configs["skin_task.yaml"]
    assert "resume_from_checkpoint: experiments/skin/articulation-xl/model.ckpt" in configs["skin_task.yaml"]


def test_plan_run_rejects_run_dir_outside_repo(settings):
    repo = settings.unirig_repo
    repo.mkdir(parents=True, exist_ok=True)
    input_model = settings.workspace / "hero.glb"
    input_model.write_bytes(b"x")
    with pytest.raises(ToolError) as exc:
        unirig.plan_run(
            settings,
            input_model=input_model,
            output_glb=settings.workspace / "out" / "hero_rigged.glb",
            run_dir=settings.workspace / "scratch",
            seed=0,
            timestamp="t",
        )
    assert exc.value.code == "INTERNAL"


def test_plan_run_rejects_invalid_skin_backend(settings):
    with pytest.raises(ToolError) as exc:
        _plan(settings, None, skin_backend="bogus")
    assert exc.value.code == "INPUT_INVALID"


# ---------------------------------------------------------------------------
# run_rig end-to-end with a fake subprocess runner
# ---------------------------------------------------------------------------
def _write_stage_output(argv: list[str], cwd: Path) -> None:
    if "src.data.extract" in argv:
        npz_dir = Path(_opt(argv, "--output_dir"))
        rel_input = _opt(argv, "--input")
        target = npz_dir / unirig._strip_suffix(rel_input) / "raw_data.npz"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"npz")
    elif argv[1] == str(unirig._RUNNER):
        target = cwd / _opt(argv, "--output")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fbx")
    elif "src.inference.merge" in argv:
        target = Path(_opt(argv, "--output"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"merged-glb")


def test_run_rig_executes_stages_with_offline_env_and_cleans_scratch(ctx, monkeypatch, tmp_path):
    settings = ctx.settings
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    monkeypatch.delenv("UNIRIGFLOW_SKIN_BACKEND", raising=False)
    monkeypatch.setenv("UNIRIGFLOW_TEST_SECRET", "must-not-leak")
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF-input-bytes")
    output_tmp = settings.out_dir / ".tmp-output.glb"
    calls: list[dict] = []
    scratch_checks: dict = {}

    def fake_run(argv, *, timeout, cwd=None, env=None, cancel_event=None, log_limit=4000, on_tick=None):
        calls.append({"argv": argv, "timeout": timeout, "cwd": cwd, "env": env})
        if not scratch_checks:
            run_dir = Path(cwd) / ".unirigflow"
            children = list(run_dir.iterdir())
            scratch_checks["dirs"] = [p.name for p in children]
            run_id = children[0].name
            scratch_checks["input"] = (run_dir / run_id / "input" / "input.glb").read_bytes()
            configs = run_dir / run_id / "configs"
            scratch_checks["configs"] = {p.name: p.read_text(encoding="utf-8") for p in configs.iterdir()}
        _write_stage_output(argv, Path(cwd))
        return subprocess.CompletedProcess(argv, 0, "stage ok", "")

    monkeypatch.setattr(unirig, "run_process", fake_run)

    info = unirig.run_rig(settings, input_model=sample, output_tmp=output_tmp, seed=5)

    assert len(calls) == 5
    assert [c["argv"][0] for c in calls] == [str(settings.unirig_python)] * 5
    repo = settings.unirig_repo.resolve()
    for call in calls:
        assert Path(call["cwd"]) == repo
        assert 0 < call["timeout"] <= settings.rig_timeout
        env = call["env"]
        assert env["HF_HOME"] == str(settings.hf_home)
        assert env["HF_HUB_CACHE"] == str(settings.hf_home / "hub")
        assert env["HF_HUB_OFFLINE"] == "1"
        assert env["TRANSFORMERS_OFFLINE"] == "1"
        assert env["PYTHONNOUSERSITE"] == "1"
        assert "UNIRIGFLOW_TEST_SECRET" not in env

    assert scratch_checks["input"] == b"glTF-input-bytes"
    assert set(scratch_checks["configs"]) == {"ar_model.yaml", "skeleton_task.yaml", "skin_transform.yaml", "skin_task.yaml"}
    assert "backend: pyrender" in scratch_checks["configs"]["skin_transform.yaml"]
    assert len(scratch_checks["dirs"]) == 1

    assert output_tmp.read_bytes() == b"merged-glb"
    assert info["warnings"] == []
    assert info["skin_backend"] == "pyrender"
    assert len(info["run_id"]) == 12
    assert info["duration_s"] >= 0
    log_path = Path(info["log_path"])
    assert log_path.is_file()
    assert log_path.parent == settings.logs_dir
    log_text = log_path.read_text(encoding="utf-8")
    assert "stage ok" in log_text and "[unirigflow] done in" in log_text
    assert "done in" in info["log_tail"]

    # Scratch directory inside the checkout is removed afterwards.
    assert not (repo / ".unirigflow").exists()


@pytest.mark.parametrize(
    "log_line,expected_hint",
    [
        ("RuntimeError: CUDA out of memory. Tried to allocate 2 GiB", "显存不足"),
        ("ImportError: undefined symbol: _ZN3cumm", "CUDA 依赖不完整"),
        ("ModuleNotFoundError: No module named 'flash_attn'", "flash-attn 不可用"),
        ("LocalEntryNotFoundError: offline mode is enabled", "离线权重缓存"),
        ("RuntimeError: CUDA driver version is insufficient", "CUDA/驱动/torch 不匹配"),
        ("Segmentation fault (core dumped)", "查看 log_tail"),
    ],
)
def test_failure_hint_matches_common_causes(log_line, expected_hint):
    assert expected_hint in unirig._failure_hint(log_line)


def test_run_rig_maps_stage_failure_to_process_failed(ctx, monkeypatch):
    settings = ctx.settings
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    output_tmp = settings.out_dir / ".tmp-output.glb"

    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 2, "progress...\nRuntimeError: CUDA out of memory", "stderr detail")

    monkeypatch.setattr(unirig, "run_process", fake_run)
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=output_tmp, seed=0)

    err = exc.value
    assert err.code == "PROCESS_FAILED"
    assert "extract_mesh" in err.message and "退出码 2" in err.message
    assert "显存不足" in err.hint
    assert "CUDA out of memory" in err.log_tail
    assert err.extra["stage"] == "extract_mesh"
    assert err.extra["returncode"] == 2
    assert Path(err.extra["log_path"]).is_file()
    assert not (settings.unirig_repo.resolve() / ".unirigflow").exists()
    assert not output_tmp.exists()


def test_run_rig_detects_missing_expected_output(ctx, monkeypatch):
    settings = ctx.settings
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    output_tmp = settings.out_dir / ".tmp-output.glb"
    monkeypatch.setattr(
        unirig,
        "run_process",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "swallowed exception", ""),
    )
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=output_tmp, seed=0)
    assert exc.value.code == "PROCESS_FAILED"
    assert "未生成预期输出" in exc.value.message
    assert "raw_data.npz" in exc.value.message
    assert exc.value.extra["stage"] == "extract_mesh"
    assert not (settings.unirig_repo.resolve() / ".unirigflow").exists()


def test_run_rig_honours_pre_set_cancel_event(ctx, monkeypatch):
    settings = ctx.settings
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    called = []

    def fake_run(argv, **kwargs):
        called.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(unirig, "run_process", fake_run)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(
            settings, input_model=sample, output_tmp=settings.out_dir / "x.glb", seed=0, cancel_event=cancel
        )
    assert exc.value.code == "CANCELLED"
    assert exc.value.extra["stage"] == "extract_mesh"
    assert called == []
    assert not (settings.unirig_repo.resolve() / ".unirigflow").exists()


def test_run_rig_maps_child_cancel_and_timeout(ctx, monkeypatch):
    settings = ctx.settings
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    output_tmp = settings.out_dir / "x.glb"

    def cancel_run(argv, **kwargs):
        raise ToolError("CANCELLED", "任务已取消", log_tail="partial")

    monkeypatch.setattr(unirig, "run_process", cancel_run)
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=output_tmp, seed=0)
    assert exc.value.code == "CANCELLED"
    assert "extract_mesh" in exc.value.message
    assert "partial" in exc.value.log_tail
    assert exc.value.extra["stage"] == "extract_mesh"

    def timeout_run(argv, **kwargs):
        raise ToolError("TIMEOUT", "进程超时", log_tail="slow")

    monkeypatch.setattr(unirig, "run_process", timeout_run)
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=output_tmp, seed=0)
    assert exc.value.code == "TIMEOUT"
    assert "extract_mesh" in exc.value.message
    assert "slow" in exc.value.log_tail
    assert exc.value.extra["stage"] == "extract_mesh"


def test_run_rig_maps_missing_executable_and_preserves_other_errors(ctx, monkeypatch):
    settings = ctx.settings
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    output_tmp = settings.out_dir / "x.glb"

    def missing(argv, **kwargs):
        raise ToolError("BACKEND_MISSING", "无法启动进程 python: not found", hint="check install")

    monkeypatch.setattr(unirig, "run_process", missing)
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=output_tmp, seed=0)
    assert exc.value.code == "BACKEND_MISSING"
    assert "not found" in exc.value.message
    assert exc.value.extra["stage"] == "extract_mesh"
    assert "log_path" in exc.value.extra

    def internal(argv, **kwargs):
        raise ToolError("INTERNAL", "unexpected")

    monkeypatch.setattr(unirig, "run_process", internal)
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=output_tmp, seed=0)
    assert exc.value.code == "INTERNAL"
    assert exc.value.message == "unexpected"


def test_run_rig_times_out_when_budget_is_exhausted(settings, monkeypatch):
    _install_fake_backend(settings)
    monkeypatch.setattr(unirig, "ensure_ready", lambda _settings: None)
    tiny = replace(settings, rig_timeout=1e-9)
    sample = tiny.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    called = []
    monkeypatch.setattr(unirig, "run_process", lambda argv, **kw: called.append(argv))
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(tiny, input_model=sample, output_tmp=tiny.out_dir / "x.glb", seed=0)
    assert exc.value.code == "TIMEOUT"
    assert "总预算" in exc.value.message
    assert called == []
    assert not (tiny.unirig_repo.resolve() / ".unirigflow").exists()


def test_run_rig_rejects_bad_skin_backend_before_running(ctx, monkeypatch):
    settings = ctx.settings
    _install_fake_backend(settings)
    _ready(settings, monkeypatch)
    monkeypatch.setenv("UNIRIGFLOW_SKIN_BACKEND", "bogus")
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    called = []
    monkeypatch.setattr(unirig, "run_process", lambda argv, **kw: called.append(argv))
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=settings.out_dir / "x.glb", seed=0)
    assert exc.value.code == "INPUT_INVALID"
    assert called == []


def test_run_rig_propagates_not_ready(settings, monkeypatch):
    monkeypatch.setattr(
        unirig,
        "gpu_status",
        lambda: {"available": False, "detail": None, "reason": "no gpu"},
    )
    sample = settings.workspace / "hero.glb"
    sample.parent.mkdir(parents=True, exist_ok=True)
    sample.write_bytes(b"glTF")
    with pytest.raises(ToolError) as exc:
        unirig.run_rig(settings, input_model=sample, output_tmp=settings.out_dir / "x.glb", seed=0)
    assert exc.value.code == "GPU_UNAVAILABLE"


# ---------------------------------------------------------------------------
# rig tool layer
# ---------------------------------------------------------------------------
def test_rig_destination_conflict_is_input_invalid(ctx):
    src = ctx.settings.out_dir / "hero.glb"
    src.write_bytes(b"glTF")
    params = rig_tool.make_params(str(src), "hero", 0)
    with pytest.raises(ToolError) as exc:
        rig_tool._destination(ctx.settings, params, src)
    assert exc.value.code == "INPUT_INVALID"
    assert "覆盖输入文件" in exc.value.message


def test_run_rig_rejects_output_overwriting_input_before_backend(ctx, monkeypatch):
    src = ctx.settings.out_dir / "hero.glb"
    src.write_bytes(b"glTF")

    def fail_ready(_settings):
        pytest.fail("backend readiness must not be reached for a conflicting output path")

    monkeypatch.setattr(unirig, "ensure_ready", fail_ready)
    params = rig_tool.make_params(str(src), "hero", 0)
    with pytest.raises(ToolError) as exc:
        rig_tool.run_rig(ctx, params)
    assert exc.value.code == "INPUT_INVALID"


def test_make_params_validates_seed(ctx):
    assert rig_tool.make_params("hero.glb", None, 0).seed == 0
    with pytest.raises(ToolError) as exc:
        rig_tool.make_params("hero.glb", None, -1)
    assert exc.value.code == "INPUT_INVALID"


def test_run_rig_tool_writes_atomically_and_cleans_tmp(ctx, monkeypatch):
    settings = ctx.settings
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    seen = {}

    monkeypatch.setattr(unirig, "ensure_ready", lambda _settings: None)

    def fake_backend(settings_arg, *, input_model, output_tmp, seed, cancel_event=None, progress=None):
        seen.update(input_model=input_model, output_tmp=output_tmp, seed=seed, cancel_event=cancel_event)
        Path(output_tmp).parent.mkdir(parents=True, exist_ok=True)
        Path(output_tmp).write_bytes(b"rigged-bytes")
        return {"duration_s": 1.25, "warnings": ["w"], "log_path": "log.txt", "log_tail": "tail"}

    monkeypatch.setattr(unirig, "run_rig", fake_backend)
    params = rig_tool.make_params("hero.glb", "custom_name", 3)
    result = rig_tool.run_rig(ctx, params)

    dst = settings.out_dir / "custom_name.glb"
    assert seen["input_model"] == sample.resolve()
    assert seen["seed"] == 3
    assert seen["cancel_event"] is None
    assert Path(seen["output_tmp"]).parent == settings.out_dir
    assert Path(seen["output_tmp"]).name.startswith(".tmp-")
    assert result["ok"] is True
    assert result["output_path"] == str(dst)
    assert result["rigged_path"] == str(dst)
    assert dst.read_bytes() == b"rigged-bytes"
    assert result["warnings"] == ["w"]
    assert result["duration_s"] == 1.25
    assert list(settings.out_dir.glob(".tmp-*")) == []


def test_run_rig_tool_rejects_empty_backend_output(ctx, monkeypatch):
    settings = ctx.settings
    sample = settings.workspace / "hero.glb"
    sample.write_bytes(b"glTF")
    monkeypatch.setattr(unirig, "ensure_ready", lambda _settings: None)
    monkeypatch.setattr(
        unirig,
        "run_rig",
        lambda settings_arg, **kw: {"duration_s": 0.1, "warnings": [], "log_path": None, "log_tail": "log"},
    )
    with pytest.raises(ToolError) as exc:
        rig_tool.run_rig(ctx, rig_tool.make_params("hero.glb", None, 0))
    assert exc.value.code == "PROCESS_FAILED"
    assert "没有生成有效的输出文件" in exc.value.message
    assert exc.value.log_tail == "log"
    assert list(settings.out_dir.glob("*.glb")) == []
    assert list(settings.out_dir.glob(".tmp-*")) == []
