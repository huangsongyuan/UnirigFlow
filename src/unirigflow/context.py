"""Application context shared by all tools (settings + job manager)."""

from __future__ import annotations

from dataclasses import dataclass

from .config import Settings, ensure_dirs, settings_from_env
from .jobs import JobManager


@dataclass
class AppContext:
    settings: Settings
    jobs: JobManager

    @classmethod
    def from_env(cls) -> AppContext:
        settings = settings_from_env()
        ensure_dirs(settings)
        return cls(
            settings=settings,
            jobs=JobManager(
                settings.jobs_dir,
                max_job_files=settings.job_max_files,
                max_job_age_days=settings.job_max_age_days,
            ),
        )
