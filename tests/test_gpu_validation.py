import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load_collect_env():
    path = REPO / "scripts" / "collect_env.py"
    spec = importlib.util.spec_from_file_location("collect_env", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_torch_variant_from_version_and_cuda_fallback():
    collect_env = _load_collect_env()
    assert collect_env._torch_variant({"torch": "2.7.1+cu126"}) == "cu126"
    assert collect_env._torch_variant({"torch": "2.5.1+cu118"}) == "cu118"
    assert collect_env._torch_variant({"torch": "2.6.0", "torch_cuda": "12.4"}) == "cu124"
    assert collect_env._torch_variant({"torch": "2.7.0", "torch_cuda": None}) == "未知"
    assert collect_env._torch_variant({}) == "未知"


def test_collect_env_markdown_contains_matrix_row_and_versions():
    collect_env = _load_collect_env()
    info = {
        "collected_at": "2026-01-02T03:04:05Z",
        "unirigflow_version": "0.1.0",
        "system": {
            "platform": "Linux-6.8.0-x86_64",
            "machine": "x86_64",
            "python": "3.12.10",
            "is_wsl": True,
        },
        "nvidia_smi": {
            "available": True,
            "gpus": ["NVIDIA GeForce RTX 4090, 24564 MiB, 570.00"],
            "cuda_version": "12.8",
            "raw": "",
        },
        "doctor": {
            "unirig": {
                "commit_installed": "6793c6640ff01c8fb389f3993434124bb43d2933",
                "commit_pinned": "6793c6640ff01c8fb389f3993434124bb43d2933",
                "weights_present": True,
            },
            "blender": {"version": "Blender 4.2.3"},
            "modes": {"inspect_rig": True, "postprocess_rig": True, "rig_character": True},
            "warnings": [],
        },
        "unirig_packages": {
            "python": "3.11.9",
            "torch": "2.7.1+cu126",
            "torch_cuda": "12.6",
            "cuda_available": True,
            "torchvision": "0.22.1+cu126",
            "spconv": "2.3.8",
            "cumm": "0.5.3",
            "torch_scatter": "2.1.2+pt27cu126",
            "torch_cluster": "1.6.3+pt27cu126",
            "flash_attn": None,
        },
        "torch_variant": "cu126",
    }
    md = collect_env.render_markdown(info)
    for token in (
        "# UniRigFlow GPU 验证报告",
        "NVIDIA GeForce RTX 4090",
        "CUDA 12.8",
        "WSL: 是",
        "cu126",
        "2.7.1+cu126",
        "spconv | 2.3.8",
        "6793c6640ff01c8fb389f3993434124bb43d2933",
        "Blender 4.2.3",
        "rig_character=yes",
        "原始 doctor JSON",
        "填入 docs/install-matrix.md 的一行",
    ):
        assert token in md, token
    assert "| 日期 | 环境 | 变体 |" in md


def test_validate_gpu_script_runs_all_validation_steps():
    path = REPO / "scripts" / "validate_gpu.sh"
    assert path.is_file() and path.stat().st_mode & 0o111
    text = path.read_text(encoding="utf-8")
    for token in (
        "set -euo pipefail",
        "unirigflow.doctor",
        "scripts/fetch_weights.py --check",
        "UNIRIGFLOW_RUN_GPU_TESTS=1",
        "tests/test_gpu_integration.py",
        "./scripts/smoke.sh",
        "scripts/collect_env.py --output",
        "gpu-validation.md",
    ):
        assert token in text, token


def test_gpu_validation_docs_changelog_and_release_config_exist():
    for relative in (
        "docs/gpu-validation.md",
        "CHANGELOG.md",
        ".github/release.yml",
        "scripts/collect_env.py",
        "scripts/validate_gpu.sh",
    ):
        assert (REPO / relative).is_file(), relative
    doc = (REPO / "docs" / "gpu-validation.md").read_text(encoding="utf-8")
    for token in ("./install.sh --with-weights --yes", "./scripts/validate_gpu.sh", "docs/install-matrix.md", "wsl.md"):
        assert token in doc, token
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [Unreleased]" in changelog
    assert "0.1.0" in changelog
    assert "非官方" in changelog
    release_config = (REPO / ".github" / "release.yml").read_text(encoding="utf-8")
    assert "changelog:" in release_config
    assert "categories:" in release_config
    assert '"*"' in release_config


def test_ci_has_windows_powershell_parse_job():
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for token in (
        "windows-latest",
        "Windows PowerShell 5.1",
        "PowerShell 7",
        "System.Management.Automation.Language.Parser",
        "UTF-8 BOM",
    ):
        assert token in ci, token
