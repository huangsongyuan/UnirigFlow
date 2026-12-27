#!/usr/bin/env python3
"""Validate release artifacts (wheel + sdist) without publishing them.

Checks that the packages contain the Blender script, UniRig configs and license
notices, and that they never contain model weights, virtualenvs or binaries.
"""

from __future__ import annotations

import argparse
import re
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_SUFFIXES = (
    ".ckpt",
    ".safetensors",
    ".pth",
    ".pt",
    ".onnx",
    ".so",
    ".dylib",
    ".dll",
    ".exe",
    ".bin",
)
FORBIDDEN_PARTS = ("unirig-venv", ".venv", "__pycache__", ".pytest_cache", "models--", "workspace/out")
FORBIDDEN_FILES = {"blender", "blender.exe"}

WHEEL_REQUIRED_SUFFIXES = (
    "unirigflow/server.py",
    "unirigflow/blender_scripts/fix_rig.py",
    "unirigflow/backends/run_unirig.py",
    "unirigflow/backends/_flash_attn_compat.py",
    "unirigflow/unirig_configs/skeleton_task.yaml",
    "unirigflow/unirig_configs/skin_task.yaml",
    "unirigflow/unirig_configs/skin_transform.yaml",
    "unirigflow/unirig_configs/unirig_ar_350m_sdpa.yaml",
    "licenses/LICENSE",
    "licenses/THIRD_PARTY_NOTICES.md",
)

SDIST_REQUIRED = (
    "pyproject.toml",
    "README.md",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "install.sh",
    "install.ps1",
    "scripts/fetch_weights.py",
    "src/unirigflow/server.py",
    "src/unirigflow/blender_scripts/fix_rig.py",
    "src/unirigflow/unirig_configs/skeleton_task.yaml",
    "src/unirigflow/unirig_configs/skin_task.yaml",
    "src/unirigflow/unirig_configs/skin_transform.yaml",
    "src/unirigflow/unirig_configs/unirig_ar_350m_sdpa.yaml",
)


def _forbidden_members(names: list[str]) -> list[str]:
    bad: list[str] = []
    for name in names:
        normalized = name.replace("\\", "/")
        lower = normalized.lower()
        if lower.endswith(FORBIDDEN_SUFFIXES):
            bad.append(f"forbidden file type: {name}")
        elif Path(normalized).name.lower() in FORBIDDEN_FILES:
            bad.append(f"forbidden binary: {name}")
        elif any(part in lower for part in FORBIDDEN_PARTS):
            bad.append(f"forbidden path: {name}")
    return bad


def check_wheel(path: Path, expected_version: str | None = None) -> list[str]:
    errors: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        metadata_name = next((n for n in names if re.fullmatch(r"unirigflow-[^/]+\.dist-info/METADATA", n)), None)
        metadata = zf.read(metadata_name).decode("utf-8") if metadata_name else ""
    for suffix in WHEEL_REQUIRED_SUFFIXES:
        if not any(n == suffix or n.endswith("/" + suffix) for n in names):
            errors.append(f"wheel missing {suffix}")
    errors.extend(_forbidden_members(names))
    if not metadata_name:
        errors.append("wheel missing dist-info/METADATA")
    else:
        match = re.search(r"^Version: (.+)$", metadata, re.MULTILINE)
        version = match.group(1).strip() if match else None
        if expected_version and version != expected_version:
            errors.append(f"wheel version {version!r} != expected {expected_version!r}")
    return errors


def check_sdist(path: Path, expected_version: str | None = None) -> list[str]:
    errors: list[str] = []
    with tarfile.open(path, "r:gz") as tf:
        names = tf.getnames()
        pkg_info = next((n for n in names if n.count("/") == 1 and n.endswith("/PKG-INFO")), None)
        metadata = ""
        if pkg_info:
            member = tf.extractfile(pkg_info)
            if member is not None:
                metadata = member.read().decode("utf-8")
    # Strip the top-level directory (unirigflow-<version>/).
    relative = {n.split("/", 1)[1] for n in names if "/" in n}
    for required in SDIST_REQUIRED:
        if required not in relative:
            errors.append(f"sdist missing {required}")
    errors.extend(_forbidden_members(names))
    if not pkg_info:
        errors.append("sdist missing PKG-INFO")
    else:
        match = re.search(r"^Version: (.+)$", metadata, re.MULTILINE)
        version = match.group(1).strip() if match else None
        if expected_version and version != expected_version:
            errors.append(f"sdist version {version!r} != expected {expected_version!r}")
    return errors


def project_version() -> str:
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check UniRigFlow release artifacts")
    parser.add_argument("dist_dir", nargs="?", default="dist")
    args = parser.parse_args(argv)
    dist = Path(args.dist_dir)
    if not dist.is_dir():
        print(f"dist directory not found: {dist}", file=sys.stderr)
        return 1
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if not wheels or not sdists:
        print(f"expected at least one .whl and one .tar.gz in {dist}", file=sys.stderr)
        return 1
    expected = project_version()
    errors: list[str] = []
    for wheel in wheels:
        errors.extend(f"{wheel.name}: {e}" for e in check_wheel(wheel, expected))
    for sdist in sdists:
        errors.extend(f"{sdist.name}: {e}" for e in check_sdist(sdist, expected))
    if errors:
        print("release artifact check FAILED:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print(f"OK: checked {len(wheels)} wheel(s) and {len(sdists)} sdist(s) for version {expected} in {dist}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
