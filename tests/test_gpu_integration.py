"""Real end-to-end GPU integration test (opt-in).

Run on Linux/WSL2 + NVIDIA GPU after ./install.sh and fetch_weights.py:

    UNIRIGFLOW_RUN_GPU_TESTS=1 .venv/bin/python -m pytest tests/test_gpu_integration.py -m gpu -s

Skipped by default unless UNIRIGFLOW_RUN_GPU_TESTS=1 is set (see conftest.py).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from unirigflow.backends import unirig
from unirigflow.config import ensure_dirs, settings_from_env
from unirigflow.context import AppContext
from unirigflow.glb import inspect_glb
from unirigflow.jobs import JobManager
from unirigflow.tools import rig as rig_tool

pytestmark = pytest.mark.gpu

ROOT = Path(__file__).resolve().parents[1]


def _load_make_sample():
    path = ROOT / "scripts" / "make_sample.py"
    spec = importlib.util.spec_from_file_location("unirigflow_make_sample_gpu_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_real_unirig_rigs_sample_model():
    settings = settings_from_env()
    ensure_dirs(settings)
    # Fail with the precise ToolError (GPU_UNAVAILABLE / BACKEND_MISSING) instead of mid-test.
    unirig.ensure_ready(settings)

    ctx = AppContext(settings=settings, jobs=JobManager(settings.jobs_dir))
    try:
        sample = settings.workspace / "gpu_test_sample.glb"
        _load_make_sample().write_sample_glb(sample)

        params = rig_tool.make_params(sample.name, "gpu_test_sample_rigged", 0)
        result = rig_tool.run_rig(ctx, params)

        assert result["ok"] is True
        out = Path(result["output_path"])
        assert out == settings.out_dir / "gpu_test_sample_rigged.glb"
        assert out.is_file() and out.stat().st_size > 0
        assert Path(result["log_path"]).is_file()

        report = inspect_glb(out)
        assert report["ok"] is True, report
        assert report["skin_count"] >= 1, report
        assert report["bone_count"] >= 1, report
        assert report["unweighted_vertices"] < report["vertex_count"], report
        assert report["max_influences"] >= 1, report
        print("GPU integration inspect report:", report)
    finally:
        ctx.jobs.shutdown()
