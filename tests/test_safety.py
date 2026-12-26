import sys
import threading
import time

import pytest

from unirigflow.errors import ToolError
from unirigflow.safety import (
    FileLock,
    find_blender,
    normalize_stem,
    output_path,
    resolve_in_workspace,
    run_process,
)


def test_relative_path_resolves_inside_workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    model = ws / "hero.glb"
    model.write_bytes(b"glTF")
    assert resolve_in_workspace("hero.glb", ws, suffixes=(".glb",)) == model.resolve()


def test_parent_escape_is_denied(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "secret.glb").write_bytes(b"x")
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace("../secret.glb", ws)
    assert exc.value.code == "PATH_DENIED"


def test_absolute_path_outside_workspace_is_denied(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"x")
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace(str(outside), ws)
    assert exc.value.code == "PATH_DENIED"


def test_symlink_escape_is_denied(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"x")
    link = ws / "link.glb"
    link.symlink_to(outside)
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace("link.glb", ws)
    assert exc.value.code == "PATH_DENIED"


def test_suffix_size_and_emptiness_are_checked(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "notes.txt").write_text("x")
    (ws / "empty.glb").write_bytes(b"")
    (ws / "big.glb").write_bytes(b"x" * 11)
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace("notes.txt", ws, suffixes=(".glb",))
    assert exc.value.code == "INPUT_INVALID"
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace("empty.glb", ws)
    assert exc.value.code == "INPUT_INVALID"
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace("big.glb", ws, max_bytes=10)
    assert exc.value.code == "INPUT_INVALID"
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace("missing.glb", ws)
    assert exc.value.code == "NOT_FOUND"
    with pytest.raises(ToolError) as exc:
        resolve_in_workspace("  ", ws)
    assert exc.value.code == "INPUT_INVALID"


def test_output_path_never_escapes_out_dir(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    for name in ("../../evil", "/etc/passwd", "a/b/c", "..", "hero.glb"):
        dst = output_path(ws, name, fallback_stem="fallback")
        assert dst.parent == (ws / "out").resolve()
        assert dst.suffix == ".glb"
        assert ".." not in dst.name
    assert normalize_stem("hero.glb", "x") == "hero"
    assert normalize_stem(None, "fallback stem!") == "fallback_stem"


def test_run_process_ok_and_minimal_env(monkeypatch):
    monkeypatch.setenv("UNIRIGFLOW_TEST_SECRET", "top-secret")
    code = "import os,sys; print(os.environ.get('UNIRIGFLOW_TEST_SECRET','absent')); sys.exit(0)"
    completed = run_process([sys.executable, "-c", code], timeout=20)
    assert completed.returncode == 0
    assert completed.stdout.strip() == "absent"


def test_run_process_missing_binary():
    with pytest.raises(ToolError) as exc:
        run_process(["/nonexistent/binary-xyz"], timeout=5)
    assert exc.value.code == "BACKEND_MISSING"


def test_run_process_timeout_kills_child():
    started = time.monotonic()
    with pytest.raises(ToolError) as exc:
        run_process([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.6)
    assert exc.value.code == "TIMEOUT"
    assert time.monotonic() - started < 10


def test_run_process_cancellation():
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    with pytest.raises(ToolError) as exc:
        run_process([sys.executable, "-c", "import time; time.sleep(30)"], timeout=30, cancel_event=cancel)
    assert exc.value.code == "CANCELLED"


def test_file_lock_serialises_and_honours_cancel(tmp_path):
    path = tmp_path / "locks" / "heavy.lock"
    order: list[str] = []
    first_has_lock = threading.Event()

    def holder():
        with FileLock(path):
            order.append("first-in")
            first_has_lock.set()
            time.sleep(0.3)
            order.append("first-out")

    thread = threading.Thread(target=holder)
    thread.start()
    assert first_has_lock.wait(5)
    with FileLock(path, poll=0.02):
        order.append("second-in")
    thread.join(5)
    assert order == ["first-in", "first-out", "second-in"]

    cancel = threading.Event()
    with FileLock(path):
        threading.Timer(0.15, cancel.set).start()
        started = time.monotonic()
        with pytest.raises(ToolError) as exc, FileLock(path, cancel_event=cancel, poll=0.02):
            pass
        assert exc.value.code == "CANCELLED"
        assert time.monotonic() - started >= 0.1


def test_find_blender_override(tmp_path):
    fake = tmp_path / "blender"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    assert find_blender(str(fake)) == fake
    # An explicit override that does not exist must not silently fall back to PATH.
    assert find_blender(str(tmp_path / "missing-blender")) is None
