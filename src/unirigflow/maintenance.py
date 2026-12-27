"""Bounded retention for runtime artifacts (logs and job records).

Deletion is best-effort: a locked/unreadable file is skipped instead of failing a tool.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Settings


def prune_files(
    directory: Path,
    *,
    patterns: Iterable[str] = ("*",),
    max_files: int | None = None,
    max_age_days: float | None = None,
    keep: Iterable[Path] = (),
) -> int:
    """Delete files matching *patterns* older than *max_age_days* or beyond *max_files*.

    Keeps the newest files by mtime. Returns the number of files removed.
    """
    root = Path(directory)
    if not root.is_dir():
        return 0
    keep_resolved = {Path(p).resolve() for p in keep}
    entries: list[tuple[float, Path]] = []
    seen: set[Path] = set()
    for pattern in patterns:
        for path in root.glob(pattern):
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            try:
                if path.resolve() in keep_resolved:
                    continue
                entries.append((path.stat().st_mtime, path))
            except OSError:
                continue
    entries.sort(key=lambda item: item[0], reverse=True)  # newest first
    now = time.time()
    removed = 0
    for index, (mtime, path) in enumerate(entries):
        too_old = max_age_days is not None and (now - mtime) > max_age_days * 86400
        too_many = max_files is not None and index >= max_files
        if not (too_old or too_many):
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def prune_logs(settings: Settings) -> int:
    """Apply log retention configured on a Settings instance."""
    return prune_files(
        settings.logs_dir,
        patterns=("rig-*.log",),
        max_files=settings.log_max_files,
        max_age_days=settings.log_max_age_days,
    )


def dir_stats(directory: Path, pattern: str) -> tuple[int, int]:
    """Return (file_count, total_bytes) for doctor/summary output; never raises."""
    count = 0
    total = 0
    with contextlib.suppress(OSError):
        for path in Path(directory).glob(pattern):
            try:
                if path.is_file():
                    count += 1
                    total += path.stat().st_size
            except OSError:
                continue
    return count, total
