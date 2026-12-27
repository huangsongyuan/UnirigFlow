#!/usr/bin/env python3
"""Fetch pinned UniRig weights into <data_dir>/models (never into this repository).

- Revision, size and sha256 are pinned in `unirigflow.weights`.
- Every file is verified before it is placed into the local HuggingFace cache
  (blobs/<sha256> + snapshots/<revision>/... + refs/main), so runtime tools work
  with HF_HUB_OFFLINE=1 / TRANSFORMERS_OFFLINE=1 and never touch the network.
- Requires interaction unless --yes is passed. `--check` only verifies the cache.
- Set HF_ENDPOINT=https://hf-mirror.com when huggingface.co is unreachable.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unirigflow import __version__  # noqa: E402
from unirigflow.config import Settings, settings_from_env  # noqa: E402
from unirigflow.weights import (  # noqa: E402
    HUGGINGFACE_REPO,
    HUGGINGFACE_REVISION,
    OPT_REPO,
    OPT_REVISION,
    WEIGHT_FILES,
    WeightFile,
    cached_path,
    is_cached,
    place_verified_file,
    sha256_file,
    total_download_bytes,
)

_CHUNK = 8 * 1024 * 1024


def _mib(size: int) -> str:
    return f"{size / 1048576:.1f} MiB"


def _print_plan(missing: list[WeightFile], cached: list[WeightFile], endpoint: str) -> None:
    print("UniRig 模型权重（HuggingFace 固定 revision，不随仓库分发）")
    print(f"  UniRig   : {HUGGINGFACE_REPO} @ {HUGGINGFACE_REVISION}")
    print(f"  许可/来源 : https://huggingface.co/{HUGGINGFACE_REPO} 模型卡标注 license: mit；使用前请自行阅读模型卡")
    print(f"  OPT 配置 : {OPT_REPO} @ {OPT_REVISION}")
    print(f"  下载端点 : {endpoint}（可用 HF_ENDPOINT 覆盖，例如 https://hf-mirror.com）")
    print("  缓存目录 : <data_dir>/models/hf")
    print()
    for entry in WEIGHT_FILES:
        state = "已缓存且校验通过" if entry in cached else "待下载"
        print(f"  [{state}] {entry.label}: {entry.filename} ({_mib(entry.size)})")
        print(f"      sha256 {entry.sha256}")
    if missing:
        print()
        print(f"将下载 {len(missing)} 个文件，共 {_mib(total_download_bytes(missing))}。")
        print("模型权重较大（约 5.5 GiB）；请确保磁盘空间充足，并遵守模型卡许可。")


def _open_url(request: urllib.request.Request, timeout: float):
    return urllib.request.urlopen(request, timeout=timeout)


def download_file(url: str, destination: Path, *, timeout: float = 120.0) -> None:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": f"unirigflow/{__version__} weight-fetcher"},
    )
    with _open_url(request, timeout) as response, destination.open("wb") as handle:
        while True:
            chunk = response.read(_CHUNK)
            if not chunk:
                break
            handle.write(chunk)


def _confirm() -> bool:
    try:
        answer = input("继续下载并校验? [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def fetch_entry(settings: Settings, entry: WeightFile, *, endpoint: str | None = None) -> bool:
    """Download one entry to a temp file, verify size+sha256, then place it in the cache."""
    url = entry.url(endpoint)
    download_dir = settings.hf_home / ".downloads"
    download_dir.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=download_dir, prefix=f".{entry.sha256[:12]}-", suffix=".part", delete=False
        ) as handle:
            tmp_path = Path(handle.name)
        print(f"下载 {entry.filename} ({_mib(entry.size)}) ...", flush=True)
        download_file(url, tmp_path)
        actual_size = tmp_path.stat().st_size
        if actual_size != entry.size:
            raise ValueError(f"大小不匹配: 期望 {entry.size}，实际 {actual_size}")
        actual_sha = sha256_file(tmp_path)
        if actual_sha != entry.sha256:
            raise ValueError(f"sha256 不匹配: 期望 {entry.sha256}，实际 {actual_sha}")
        snapshot = place_verified_file(settings, entry, tmp_path)
        tmp_path = None
        print(f"  OK {entry.filename} -> {snapshot}")
        return True
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            if download_dir.is_dir() and not any(download_dir.iterdir()):
                download_dir.rmdir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="下载并校验 UniRig 固定 revision 的模型权重（不进入仓库）")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过交互确认（用于自动化）")
    parser.add_argument("--check", action="store_true", help="只校验本地缓存（完整 sha256），不下载")
    args = parser.parse_args(argv)

    try:
        settings = settings_from_env()
    except (ValueError, OSError) as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    endpoint = (os.environ.get("HF_ENDPOINT") or "https://huggingface.co").rstrip("/")

    cached: list[WeightFile] = []
    missing: list[WeightFile] = []
    print("校验本地缓存（sha256）...")
    for entry in WEIGHT_FILES:
        if is_cached(settings, entry, verify_hash=True):
            cached.append(entry)
            print(f"  OK {entry.filename}")
        else:
            if cached_path(settings, entry).exists():
                print(f"  ! 已缓存文件缺失/大小不符/校验失败，将重新下载: {entry.filename}")
            missing.append(entry)

    if args.check:
        if not missing:
            print("全部权重已缓存并通过 sha256 校验。")
            return 0
        print("缺少或校验失败的权重:", file=sys.stderr)
        for entry in missing:
            print(f"  - {entry.filename}", file=sys.stderr)
        print("运行 .venv/bin/python scripts/fetch_weights.py --yes 下载。", file=sys.stderr)
        return 1

    if not missing:
        print("全部权重已缓存并通过 sha256 校验，无需下载。")
        return 0

    _print_plan(missing, cached, endpoint)
    if not args.yes and not _confirm():
        print("已取消，未下载任何文件。", file=sys.stderr)
        return 1

    settings.hf_home.mkdir(parents=True, exist_ok=True)
    failed = 0
    for entry in missing:
        try:
            fetch_entry(settings, entry, endpoint=endpoint)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            failed += 1
            print(f"下载失败 {entry.filename}: {exc}", file=sys.stderr)
            print(
                f"  提示: 检查网络；若 huggingface.co 不可达，可设置 HF_ENDPOINT=https://hf-mirror.com 后重试。"
                f"\n  示例: HF_ENDPOINT=https://hf-mirror.com .venv/bin/python scripts/fetch_weights.py --yes"
                f"\n  请求地址: {entry.url(endpoint)}",
                file=sys.stderr,
            )
            break
    if failed:
        print("权重获取未完成；已下载并通过校验的文件会保留在缓存中，重跑本脚本会跳过它们。", file=sys.stderr)
        return 1

    # Final full verification of everything we expect in the cache.
    bad = [entry for entry in WEIGHT_FILES if not is_cached(settings, entry, verify_hash=True)]
    if bad:
        print("缓存最终校验失败: " + ", ".join(e.filename for e in bad), file=sys.stderr)
        return 1
    print(f"全部权重已下载到 {settings.hf_home} 并通过 sha256 校验。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
