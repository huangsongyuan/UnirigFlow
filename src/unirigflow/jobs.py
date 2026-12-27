"""Job store and single-worker job manager.

Every tool call becomes a job record (JSON on disk under <data_dir>/jobs).

- Synchronous calls run inline (run_now) and still leave a record.
- job=true calls are queued on a single worker, so two heavy jobs can never run
  at the same time inside one server process (the GPU lock file covers multiple processes).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import ToolError
from .maintenance import prune_files

_JOB_ID_RE = re.compile(r"^[0-9a-f]{12}$")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class JobHandle:
    id: str
    cancel_event: threading.Event = field(default_factory=threading.Event)
    _progress: Callable[[float, str], None] | None = field(default=None, repr=False)

    def report_progress(self, fraction: float, message: str = "") -> None:
        """Record progress on the job record and notify any attached listener."""
        if self._progress is not None:
            self._progress(fraction, message)


class JobStore:
    """One JSON file per job; writes are atomic so a crash cannot leave half a file."""

    def __init__(self, root: Path, *, max_files: int | None = None, max_age_days: float | None = None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_files = max_files
        self.max_age_days = max_age_days
        self._lock = threading.RLock()
        self.prune()

    def prune(self, *, keep: tuple[str, ...] = ()) -> int:
        """Delete old job records beyond the configured retention limits."""
        return prune_files(
            self.root,
            patterns=("*.json",),
            max_files=self.max_files,
            max_age_days=self.max_age_days,
            keep=[self._path(job_id) for job_id in keep if _JOB_ID_RE.match(job_id)],
        )

    def _path(self, job_id: str) -> Path:
        if not _JOB_ID_RE.match(job_id or ""):
            raise KeyError(job_id)
        return self.root / f"{job_id}.json"

    def write(self, job: dict[str, Any]) -> None:
        path = self._path(job["id"])
        tmp = path.with_suffix(".json.tmp")
        data = json.dumps(job, ensure_ascii=False, indent=2, default=str)
        with self._lock:
            tmp.write_text(data, encoding="utf-8")
            os.replace(tmp, path)

    def read(self, job_id: str) -> dict[str, Any]:
        path = self._path(job_id)
        with self._lock:
            return json.loads(path.read_text(encoding="utf-8"))

    def list_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        with self._lock:
            for path in sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
                try:
                    items.append(json.loads(path.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue
        return items


class JobManager:
    def __init__(
        self,
        root: Path,
        max_workers: int = 1,
        *,
        max_job_files: int | None = 200,
        max_job_age_days: float | None = 14.0,
    ) -> None:
        self.store = JobStore(root, max_files=max_job_files, max_age_days=max_job_age_days)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="unirigflow-job")
        self._lock = threading.RLock()
        self._events: dict[str, threading.Event] = {}
        self._futures: dict[str, Future[None]] = {}

    # -- creation ---------------------------------------------------------
    def _create(self, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        # Keep the store bounded while the server stays up, but never drop a job this process still tracks.
        with self._lock:
            active = tuple(self._events.keys())
        self.store.prune(keep=active)
        job = {
            "id": uuid.uuid4().hex[:12],
            "tool": tool,
            "status": "queued",
            "params": params,
            "created_at": _now(),
            "started_at": None,
            "finished_at": None,
            "progress": None,
            "result": None,
            "error": None,
        }
        self.store.write(job)
        return job

    def submit(
        self,
        tool: str,
        params: dict[str, Any],
        fn: Callable[[JobHandle], dict[str, Any]],
        *,
        on_progress: Callable[[str, float, str], None] | None = None,
    ) -> dict[str, Any]:
        job = self._create(tool, params)
        handle = JobHandle(job["id"], threading.Event())
        with self._lock:
            self._events[handle.id] = handle.cancel_event
            future = self._pool.submit(self._execute, handle, fn, False, on_progress)
            self._futures[handle.id] = future
            future.add_done_callback(lambda _f, jid=handle.id: self._cleanup(jid))
        return {"ok": True, "job_id": handle.id, "status": "queued", "poll_with": "get_job"}

    def run_now(
        self,
        tool: str,
        params: dict[str, Any],
        fn: Callable[[JobHandle], dict[str, Any]],
        *,
        on_progress: Callable[[str, float, str], None] | None = None,
    ) -> dict[str, Any]:
        job = self._create(tool, params)
        handle = JobHandle(job["id"], threading.Event())
        with self._lock:
            self._events[handle.id] = handle.cancel_event
        try:
            result = self._execute(handle, fn, True, on_progress)
        finally:
            self._cleanup(handle.id)
        assert result is not None
        return result

    # -- execution --------------------------------------------------------
    def _execute(
        self,
        handle: JobHandle,
        fn: Callable[[JobHandle], dict[str, Any]],
        raise_errors: bool,
        on_progress: Callable[[str, float, str], None] | None = None,
    ) -> dict[str, Any] | None:
        handle._progress = lambda fraction, message="": self._record_progress(handle.id, fraction, message, on_progress)
        job = self.store.read(handle.id)
        if handle.cancel_event.is_set():
            self._finish(handle.id, status="cancelled")
            if raise_errors:
                raise ToolError("CANCELLED", "任务已取消")
            return None
        job.update(status="running", started_at=_now())
        self.store.write(job)
        try:
            result = fn(handle)
        except ToolError as exc:
            self._finish(handle.id, status="cancelled" if exc.code == "CANCELLED" else "failed", error=exc.to_dict())
            if raise_errors:
                raise
            return None
        except Exception as exc:  # noqa: BLE001 - never let a worker thread die silently
            err = ToolError("INTERNAL", f"{type(exc).__name__}: {exc}")
            self._finish(handle.id, status="failed", error=err.to_dict())
            if raise_errors:
                raise err from exc
            return None
        if handle.cancel_event.is_set():
            self._finish(handle.id, status="cancelled", error=ToolError("CANCELLED", "任务已取消").to_dict())
            if raise_errors:
                raise ToolError("CANCELLED", "任务已取消")
            return None
        self._finish(handle.id, status="succeeded", result=result)
        return result

    def _finish(self, job_id: str, *, status: str, result: dict[str, Any] | None = None, error: dict[str, Any] | None = None) -> None:
        try:
            job = self.store.read(job_id)
        except (KeyError, FileNotFoundError):
            return
        job.update(status=status, finished_at=_now(), result=result, error=error, progress=None)
        self.store.write(job)

    def _cleanup(self, job_id: str) -> None:
        with self._lock:
            self._events.pop(job_id, None)
            self._futures.pop(job_id, None)

    # -- query / control --------------------------------------------------
    def _record_progress(
        self, job_id: str, fraction: float, message: str, listener: Callable[[str, float, str], None] | None
    ) -> None:
        fraction = max(0.0, min(1.0, float(fraction)))
        self.set_progress(job_id, fraction, message)
        if listener is not None:
            # Progress is advisory: a failing listener must never fail the job.
            with contextlib.suppress(Exception):
                listener(job_id, fraction, message)

    def set_progress(self, job_id: str, fraction: float, message: str = "") -> None:
        try:
            job = self.store.read(job_id)
        except (KeyError, FileNotFoundError):
            return
        job["progress"] = {"fraction": max(0.0, min(1.0, fraction)), "message": message}
        self.store.write(job)

    def get(self, job_id: str) -> dict[str, Any]:
        try:
            job = self.store.read(job_id)
        except (KeyError, FileNotFoundError) as exc:
            raise ToolError("NOT_FOUND", f"job 不存在: {job_id}", hint="job_id 来自 rig_character(..., job=true) 的返回值") from exc
        event = self._events.get(job_id)
        job["cancel_requested"] = bool(event and event.is_set())
        return job

    def cancel(self, job_id: str) -> dict[str, Any]:
        try:
            job = self.store.read(job_id)
        except (KeyError, FileNotFoundError) as exc:
            raise ToolError("NOT_FOUND", f"job 不存在: {job_id}") from exc
        with self._lock:
            event = self._events.get(job_id)
            future = self._futures.get(job_id)
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return {"ok": True, "job_id": job_id, "status": job["status"], "note": "任务已结束，无需取消"}
        if event is None:
            return {"ok": True, "job_id": job_id, "status": job["status"], "note": "任务不在当前服务进程中运行（可能随上次服务退出而中断）"}
        event.set()
        if job["status"] == "queued" and future is not None and future.cancel():
            self._finish(job_id, status="cancelled", error=ToolError("CANCELLED", "任务在排队时被取消").to_dict())
            self._cleanup(job_id)
            return {"ok": True, "job_id": job_id, "status": "cancelled"}
        current = self.store.read(job_id)["status"]
        return {"ok": True, "job_id": job_id, "status": current, "note": "已请求取消；运行中的进程会被终止，状态稍后用 get_job 查询"}

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
