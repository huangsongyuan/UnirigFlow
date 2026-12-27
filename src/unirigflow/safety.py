"""Path whitelist, output naming and hardened subprocess helpers.

Everything the Agent can touch goes through this module. Rules:
- Inputs must resolve (symlinks included) inside the configured workspace.
- No shell=True anywhere; argv is always a list.
- Child processes get a minimal environment, a hard timeout and a process-group kill.
"""

from __future__ import annotations

import contextlib
import glob
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .errors import ToolError

ALLOWED_INPUT_SUFFIXES = (".glb", ".gltf", ".obj", ".fbx")

_NAME_BAD_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def resolve_in_workspace(
    path: str | os.PathLike[str],
    workspace: Path,
    *,
    must_exist: bool = True,
    suffixes: tuple[str, ...] | None = None,
    max_bytes: int | None = None,
    label: str = "path",
) -> Path:
    """Resolve a user-supplied path and enforce the workspace whitelist."""
    ws = Path(workspace).resolve()
    raw = Path(os.path.expanduser(str(path)))
    if not str(path).strip():
        raise ToolError("INPUT_INVALID", f"{label} 不能为空")
    candidate = raw if raw.is_absolute() else ws / raw
    # Whitelist check first (non-strict resolve resolves symlinks for existing prefixes),
    # so an escaping path is reported as PATH_DENIED even when it does not exist.
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ToolError("INPUT_INVALID", f"{label} 无法解析: {path} ({exc})") from exc

    if not resolved.is_relative_to(ws):
        raise ToolError(
            "PATH_DENIED",
            f"{label} 必须位于 workspace 内: {path}",
            hint=f"workspace = {ws}；可设置 UNIRIGFLOW_WORKSPACE 调整",
        )
    if not must_exist:
        return resolved
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ToolError(
            "NOT_FOUND",
            f"{label} 不存在: {path}",
            hint=f"相对路径以 workspace 为根: {ws}",
        ) from exc
    except (OSError, RuntimeError) as exc:
        raise ToolError("INPUT_INVALID", f"{label} 无法解析: {path} ({exc})") from exc
    if not resolved.is_file():
        raise ToolError("INPUT_INVALID", f"{label} 不是文件: {path}")
    if suffixes is not None and resolved.suffix.lower() not in suffixes:
        raise ToolError(
            "INPUT_INVALID",
            f"{label} 扩展名不支持: {resolved.suffix or '(无)'}",
            hint=f"允许: {', '.join(suffixes)}",
        )
    size = resolved.stat().st_size
    if size == 0:
        raise ToolError("INPUT_INVALID", f"{label} 是空文件: {path}")
    if max_bytes is not None and size > max_bytes:
        raise ToolError(
            "INPUT_INVALID",
            f"{label} 过大: {size / 1048576:.1f} MB > {max_bytes / 1048576:.0f} MB",
            hint="可调整 UNIRIGFLOW_MAX_INPUT_MB",
        )
    return resolved


def normalize_stem(name: str | None, fallback: str) -> str:
    def clean(value: str) -> str:
        value = value.strip()
        if value.lower().endswith((".glb", ".gltf")):
            value = value.rsplit(".", 1)[0]
        return _NAME_BAD_CHARS.sub("_", value).strip("._-")

    stem = clean(name or "") or clean(fallback)
    if not stem:
        raise ToolError("INPUT_INVALID", "output_name 无效（清理后为空）")
    return stem[:80]


def output_path(workspace: Path, name: str | None, fallback_stem: str, suffix: str = ".glb") -> Path:
    """Build workspace/out/<sanitised name><suffix>; never escapes the out dir."""
    out_dir = (Path(workspace) / "out").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / (normalize_stem(name, fallback_stem) + suffix)


def atomic_replace(src: Path, dst: Path) -> None:
    os.replace(src, dst)


def minimal_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """A small, explicit environment for child processes (never the whole os.environ)."""
    keep = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.setdefault("PATH", os.defpath)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if extra:
        env.update(extra)
    return env


def tail_text(text: str | None, limit: int = 4000) -> str:
    if not text:
        return ""
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        with contextlib.suppress(OSError):
            proc.kill()


def run_process(
    cmd: list[str],
    *,
    timeout: float,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    cancel_event: threading.Event | None = None,
    log_limit: int = 4000,
    on_tick: Callable[[float], None] | None = None,
    tick_interval: float = 1.0,
) -> subprocess.CompletedProcess[str]:
    """Run argv without a shell, honouring timeout and cooperative cancellation.

    *on_tick(elapsed_seconds)* is called from this thread at most once per *tick_interval*
    while the child is running, so callers can surface heartbeat progress.
    """
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env if env is not None else minimal_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=(os.name == "posix"),
        )
    except OSError as exc:
        raise ToolError(
            "BACKEND_MISSING",
            f"无法启动进程 {cmd[0]}: {exc}",
            hint="检查该程序是否已安装且可执行",
        ) from exc

    started = time.monotonic()
    deadline = started + timeout
    last_tick = started
    while True:
        if cancel_event is not None and cancel_event.is_set():
            _kill_tree(proc)
            out, err = proc.communicate()
            raise ToolError(
                "CANCELLED",
                "任务已取消",
                log_tail=tail_text((out or "") + "\n" + (err or ""), log_limit),
            )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _kill_tree(proc)
            out, err = proc.communicate()
            raise ToolError(
                "TIMEOUT",
                f"进程超时（{timeout:.0f}s）: {cmd[0]}",
                hint="可调整对应的 UNIRIGFLOW_*_TIMEOUT 环境变量",
                log_tail=tail_text((out or "") + "\n" + (err or ""), log_limit),
            )
        try:
            out, err = proc.communicate(timeout=min(remaining, 0.5))
            return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        except subprocess.TimeoutExpired:
            if on_tick is not None:
                now = time.monotonic()
                if now - last_tick >= tick_interval:
                    last_tick = now
                    with contextlib.suppress(Exception):
                        on_tick(now - started)
            continue


def _blender_candidates() -> list[Path]:
    found: list[Path] = []
    patterns: list[str] = []
    if sys.platform == "darwin":
        patterns += [
            "/Applications/Blender.app/Contents/MacOS/Blender",
            "/Applications/Blender*/Blender.app/Contents/MacOS/Blender",
            "/opt/homebrew/Caskroom/blender/*/Blender.app/Contents/MacOS/Blender",
        ]
    elif os.name == "nt":
        for base in (os.environ.get("PROGRAMFILES", r"C:\Program Files"), os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")):
            patterns.append(os.path.join(base, "Blender Foundation", "Blender*", "blender.exe"))
    else:
        patterns += [
            "/usr/bin/blender",
            "/usr/local/bin/blender",
            "/snap/bin/blender",
            "/var/lib/flatpak/exports/bin/org.blender.Blender",
            "/usr/bin/blender-*",
        ]
    for pattern in patterns:
        for hit in sorted(glob.glob(pattern), reverse=True):
            p = Path(hit)
            if p.is_file() and os.access(p, os.X_OK):
                found.append(p)
    return found


def find_blender(override: str | None = None) -> Path | None:
    """Locate a Blender executable: explicit override > PATH > well-known install paths."""
    for explicit in (override, os.environ.get("UNIRIGFLOW_BLENDER")):
        if explicit:
            p = Path(explicit).expanduser()
            if p.is_file():
                return p
            which = shutil.which(explicit)
            if which:
                return Path(which)
            return None  # explicit override that does not exist must not silently fall back
    which = shutil.which("blender")
    if which:
        return Path(which)
    candidates = _blender_candidates()
    return candidates[0] if candidates else None


class FileLock:
    """Cross-process exclusive lock (fcntl on POSIX, msvcrt on Windows).

    Serialises heavy work (UniRig inference, Blender) across server processes.
    Polls so a waiting job still honours cancellation.
    """

    def __init__(self, path: Path, *, cancel_event: threading.Event | None = None, poll: float = 0.25) -> None:
        self.path = Path(path)
        self.cancel_event = cancel_event
        self.poll = poll
        self._fd: int | None = None

    def __enter__(self) -> FileLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        while True:
            if self.cancel_event is not None and self.cancel_event.is_set():
                os.close(self._fd)
                self._fd = None
                raise ToolError("CANCELLED", "等待资源锁时任务被取消")
            try:
                if os.name == "posix":
                    import fcntl

                    fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:  # pragma: no cover - Windows fallback
                    import msvcrt

                    os.lseek(self._fd, 0, os.SEEK_SET)
                    msvcrt.locking(self._fd, msvcrt.LK_NBLCK, 1)
                os.ftruncate(self._fd, 0)
                os.write(self._fd, f"{os.getpid()}\n".encode())
                return self
            except OSError:
                time.sleep(self.poll)

    def __exit__(self, *exc_info: object) -> None:
        if self._fd is None:
            return
        try:
            if os.name == "posix":
                import fcntl

                fcntl.flock(self._fd, fcntl.LOCK_UN)
            else:  # pragma: no cover - Windows fallback
                import msvcrt

                os.lseek(self._fd, 0, os.SEEK_SET)
                msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            os.close(self._fd)
            self._fd = None
