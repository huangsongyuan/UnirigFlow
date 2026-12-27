import os
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from unirigflow.config import Settings  # noqa: E402
from unirigflow.context import AppContext  # noqa: E402
from unirigflow.jobs import JobManager  # noqa: E402


def make_settings(tmp_path: Path, **overrides) -> Settings:
    ws = tmp_path / "workspace"
    ws.mkdir(exist_ok=True)
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    values = dict(
        workspace=ws,
        data_dir=data,
        blender=None,
        unirig_python=data / "unirig-venv" / "bin" / "python",
        unirig_repo=data / "unirig" / "UniRig",
        models_dir=data / "models",
        rig_timeout=60.0,
        post_timeout=60.0,
        inspect_timeout=30.0,
        max_input_bytes=10 * 1024 * 1024,
    )
    values.update(overrides)
    return Settings(**values)


def pytest_collection_modifyitems(config, items):
    if os.environ.get("UNIRIGFLOW_RUN_GPU_TESTS") == "1":
        return
    skip_gpu = pytest.mark.skip(reason="GPU test skipped by default; set UNIRIGFLOW_RUN_GPU_TESTS=1 to run")
    for item in items:
        if "gpu" in item.keywords:
            item.add_marker(skip_gpu)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
def ctx(settings):
    for d in (settings.out_dir, settings.jobs_dir, settings.logs_dir):
        d.mkdir(parents=True, exist_ok=True)
    manager = JobManager(settings.jobs_dir)
    yield AppContext(settings=settings, jobs=manager)
    manager.shutdown()
