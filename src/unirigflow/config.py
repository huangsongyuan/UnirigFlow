"""Environment-driven settings. One place for every default."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .maintenance import prune_files, prune_logs


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be > 0")
    return value


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be > 0")
    return value


def default_data_dir() -> Path:
    env = os.environ.get("UNIRIGFLOW_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "unirigflow"
    return Path.home() / ".local" / "share" / "unirigflow"


def default_workspace() -> Path:
    env = os.environ.get("UNIRIGFLOW_WORKSPACE")
    if env:
        return Path(env).expanduser().resolve()
    # Running from a git checkout: <repo>/workspace
    repo_root = Path(__file__).resolve().parents[2]
    if (repo_root / "pyproject.toml").is_file() and (repo_root / "workspace").is_dir():
        return (repo_root / "workspace").resolve()
    # Installed elsewhere (pip/uvx): keep user data out of the package directory.
    return (Path.home() / "UniRigFlow" / "workspace").resolve()


@dataclass(frozen=True)
class Settings:
    workspace: Path
    data_dir: Path
    blender: str | None
    unirig_python: Path
    unirig_repo: Path
    models_dir: Path
    rig_timeout: float
    post_timeout: float
    inspect_timeout: float
    max_input_bytes: int
    log_max_files: int = field(default=50)
    log_max_age_days: float = field(default=14.0)
    job_max_files: int = field(default=200)
    job_max_age_days: float = field(default=14.0)

    @property
    def out_dir(self) -> Path:
        return self.workspace / "out"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def hf_home(self) -> Path:
        """Offline HuggingFace cache root (models--* live under hub/)."""
        return self.models_dir / "hf"


def settings_from_env() -> Settings:
    data_dir = default_data_dir()
    unirig_python_env = os.environ.get("UNIRIGFLOW_UNIRIG_PYTHON")
    if unirig_python_env:
        unirig_python = Path(unirig_python_env).expanduser().resolve()
    else:
        venv_bin = "Scripts/python.exe" if os.name == "nt" else "bin/python"
        unirig_python = data_dir / "unirig-venv" / venv_bin
    workspace = default_workspace()
    return Settings(
        workspace=workspace,
        data_dir=data_dir,
        blender=os.environ.get("UNIRIGFLOW_BLENDER") or None,
        unirig_python=unirig_python,
        unirig_repo=data_dir / "unirig" / "UniRig",
        models_dir=data_dir / "models",
        rig_timeout=_env_float("UNIRIGFLOW_RIG_TIMEOUT", 1800.0),
        post_timeout=_env_float("UNIRIGFLOW_POST_TIMEOUT", 600.0),
        inspect_timeout=_env_float("UNIRIGFLOW_INSPECT_TIMEOUT", 120.0),
        max_input_bytes=int(_env_float("UNIRIGFLOW_MAX_INPUT_MB", 200.0) * 1024 * 1024),
        log_max_files=_env_int("UNIRIGFLOW_LOG_MAX_FILES", 50),
        log_max_age_days=_env_float("UNIRIGFLOW_LOG_MAX_AGE_DAYS", 14.0),
        job_max_files=_env_int("UNIRIGFLOW_JOB_MAX_FILES", 200),
        job_max_age_days=_env_float("UNIRIGFLOW_JOB_MAX_AGE_DAYS", 14.0),
    )


def ensure_dirs(settings: Settings) -> None:
    for path in (settings.workspace, settings.out_dir, settings.data_dir, settings.jobs_dir, settings.logs_dir):
        path.mkdir(parents=True, exist_ok=True)
    prune_logs(settings)
    prune_files(
        settings.jobs_dir,
        patterns=("*.json",),
        max_files=settings.job_max_files,
        max_age_days=settings.job_max_age_days,
    )
