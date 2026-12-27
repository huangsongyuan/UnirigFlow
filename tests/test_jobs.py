import threading
import time

import pytest

from unirigflow.errors import ToolError


def wait_for(manager, job_id, statuses, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = manager.get(job_id)
        if job["status"] in statuses:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never reached {statuses}: {manager.get(job_id)}")


def test_run_now_success_and_failure(ctx):
    result = ctx.jobs.run_now("demo", {"x": 1}, lambda h: {"ok": True, "value": 2})
    assert result == {"ok": True, "value": 2}
    jobs = ctx.jobs.store.list_recent()
    assert jobs[0]["status"] == "succeeded"
    assert jobs[0]["result"] == {"ok": True, "value": 2}

    def boom(_handle):
        raise ToolError("INPUT_INVALID", "bad input")

    with pytest.raises(ToolError) as exc:
        ctx.jobs.run_now("demo", {}, boom)
    assert exc.value.code == "INPUT_INVALID"
    job = ctx.jobs.store.list_recent()[0]
    assert job["status"] == "failed"
    assert job["error"]["code"] == "INPUT_INVALID"


def test_unexpected_exception_becomes_internal(ctx):
    def boom(_handle):
        raise RuntimeError("kaput")

    with pytest.raises(ToolError) as exc:
        ctx.jobs.run_now("demo", {}, boom)
    assert exc.value.code == "INTERNAL"
    assert "kaput" in exc.value.message


def test_submit_poll_and_cancel_queued(ctx):
    release = threading.Event()
    started = threading.Event()

    def blocker(handle):
        started.set()
        while not release.is_set() and not handle.cancel_event.is_set():
            time.sleep(0.02)
        return {"ok": True}

    first = ctx.jobs.submit("block", {}, blocker)
    assert started.wait(5)
    second = ctx.jobs.submit("block", {}, blocker)
    assert second["status"] == "queued"
    cancelled = ctx.jobs.cancel(second["job_id"])
    assert cancelled["status"] == "cancelled"
    release.set()
    assert wait_for(ctx.jobs, first["job_id"], {"succeeded"})["result"] == {"ok": True}
    assert ctx.jobs.get(second["job_id"])["status"] == "cancelled"
    # Cancelling an already finished job is a no-op with a note.
    note = ctx.jobs.cancel(first["job_id"])
    assert note["status"] == "succeeded" and "note" in note


def test_cancel_running_job_sets_event(ctx):
    started = threading.Event()
    observed = threading.Event()

    def long_job(handle):
        started.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if handle.cancel_event.is_set():
                observed.set()
                raise ToolError("CANCELLED", "任务已取消")
            time.sleep(0.02)
        return {"ok": True}

    job = ctx.jobs.submit("long", {}, long_job)
    assert started.wait(5)
    response = ctx.jobs.cancel(job["job_id"])
    assert response["ok"] is True
    assert observed.wait(5)
    final = wait_for(ctx.jobs, job["job_id"], {"cancelled"})
    assert final["error"]["code"] == "CANCELLED"


def test_progress_updates_job_record_and_listener(ctx):
    seen = []
    mid = {}

    def job(handle):
        handle.report_progress(0.4, "working")
        mid["progress"] = ctx.jobs.get(handle.id)["progress"]
        handle.report_progress(1.0, "done")
        return {"ok": True}

    def listener(job_id, fraction, message):
        seen.append((job_id, fraction, message))
        raise RuntimeError("listener failure must not break the job")

    assert ctx.jobs.run_now("progress", {}, job, on_progress=listener) == {"ok": True}
    assert mid["progress"] == {"fraction": 0.4, "message": "working"}
    assert [(f, m) for _, f, m in seen] == [(0.4, "working"), (1.0, "done")]
    final = ctx.jobs.store.list_recent()[0]
    assert final["status"] == "succeeded"
    assert final["progress"] is None


def test_unknown_and_malicious_job_ids(ctx):
    for bad in ("deadbeefcafe", "../../etc/passwd", "", "xyz"):
        with pytest.raises(ToolError) as exc:
            ctx.jobs.get(bad)
        assert exc.value.code == "NOT_FOUND"
        with pytest.raises(ToolError):
            ctx.jobs.cancel(bad)
