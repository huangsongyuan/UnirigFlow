import os
import threading
import time

from unirigflow.config import ensure_dirs
from unirigflow.jobs import JobManager
from unirigflow.maintenance import dir_stats, prune_files, prune_logs


def _touch(path, age_days=0.0, content="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if age_days:
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
    return path


def test_prune_files_keeps_newest_by_max_files(tmp_path):
    paths = [_touch(tmp_path / f"f{i}.log", age_days=10 - i) for i in range(5)]
    removed = prune_files(tmp_path, patterns=("*.log",), max_files=2)
    assert removed == 3
    remaining = sorted(tmp_path.glob("*.log"))
    # Newest mtimes: f4 (age 6d), f3 (age 7d)
    assert remaining == [paths[3], paths[4]]


def test_prune_files_removes_old_and_keeps_active(tmp_path):
    old = _touch(tmp_path / "old.log", age_days=30)
    fresh = _touch(tmp_path / "fresh.log")
    keep_old = _touch(tmp_path / "active.log", age_days=60)
    removed = prune_files(tmp_path, patterns=("*.log",), max_files=10, max_age_days=14, keep=(keep_old,))
    assert removed == 1
    assert not old.exists()
    assert fresh.exists()
    assert keep_old.exists()


def test_prune_files_ignores_other_patterns_and_directories(tmp_path):
    log = _touch(tmp_path / "rig-a.log")
    other = _touch(tmp_path / "note.txt")
    (tmp_path / "dir.log").mkdir()
    assert prune_files(tmp_path, patterns=("rig-*.log",), max_files=0) == 1
    assert not log.exists()
    assert other.exists() and (tmp_path / "dir.log").is_dir()


def test_prune_logs_respects_settings(settings):
    for i in range(4):
        _touch(settings.logs_dir / f"rig-{i}.log", age_days=4 - i)
    assert prune_logs(settings) == 0
    settings = settings.__class__(**{**settings.__dict__, "log_max_files": 2})
    assert prune_logs(settings) == 2
    assert len(list(settings.logs_dir.glob("rig-*.log"))) == 2


def test_ensure_dirs_prunes_logs_and_jobs(settings):
    _touch(settings.logs_dir / "rig-old.log", age_days=90)
    _touch(settings.logs_dir / "rig-new.log")
    _touch(settings.jobs_dir / "aaaaaaaaaaaa.json", age_days=90)
    _touch(settings.jobs_dir / "bbbbbbbbbbbb.json")
    ensure_dirs(settings)
    assert [p.name for p in settings.logs_dir.glob("rig-*.log")] == ["rig-new.log"]
    assert [p.name for p in settings.jobs_dir.glob("*.json")] == ["bbbbbbbbbbbb.json"]


def test_job_store_prunes_old_records_on_startup(tmp_path):
    from unirigflow.jobs import JobStore

    store = JobStore(tmp_path)
    for i in range(5):
        store.write({"id": f"{i:012x}", "tool": "demo", "status": "succeeded", "created_at": "t"})
        time.sleep(0.01)
    JobStore(tmp_path, max_files=3, max_age_days=None)
    assert [j["id"] for j in store.list_recent(10)] == ["000000000004", "000000000003", "000000000002"]


def test_job_manager_prune_keeps_running_jobs(tmp_path):
    release = threading.Event()
    started = threading.Event()
    manager = JobManager(tmp_path, max_job_files=2, max_job_age_days=None)
    try:
        first = manager.submit("block", {}, lambda h: (started.set(), release.wait(5), {"ok": True})[2])
        assert started.wait(5)
        manager.submit("noop", {}, lambda h: {"ok": True})
        manager.submit("noop", {}, lambda h: {"ok": True})
        ids = [j["id"] for j in manager.store.list_recent(10)]
        assert first["job_id"] in ids
        assert len(ids) <= 5  # bounded by limit + jobs still tracked in this process
    finally:
        release.set()
        manager.shutdown()


def test_dir_stats_counts_only_files(tmp_path):
    _touch(tmp_path / "rig-1.log", content="12345")
    _touch(tmp_path / "rig-2.log", content="123")
    (tmp_path / "rig-dir.log").mkdir()
    count, total = dir_stats(tmp_path, "rig-*.log")
    assert (count, total) == (2, 8)
