#!/usr/bin/env python3
"""Execute the pinned upstream UniRig `run.py` with an optional flash-attn fallback.

Usage (cwd must be the UniRig checkout, exactly like `python run.py ...`):
    python /path/to/run_unirig.py --task=... --seed=... --input=... --output=... --npz_dir=...
"""

from __future__ import annotations

import runpy
import sys
import types
from pathlib import Path


def install_flash_attn_fallback() -> bool:
    """Return True when the built-in MHA fallback was installed."""
    try:
        import flash_attn.modules.mha  # noqa: F401

        return False
    except Exception:  # ImportError, or broken CUDA extension import
        for name in ("flash_attn.modules.mha", "flash_attn.modules", "flash_attn"):
            sys.modules.pop(name, None)
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from _flash_attn_compat import MHA

    flash_attn = types.ModuleType("flash_attn")
    flash_attn.__path__ = []  # type: ignore[attr-defined]
    modules = types.ModuleType("flash_attn.modules")
    modules.__path__ = []  # type: ignore[attr-defined]
    mha = types.ModuleType("flash_attn.modules.mha")
    mha.MHA = MHA  # type: ignore[attr-defined]
    flash_attn.modules = modules  # type: ignore[attr-defined]
    modules.mha = mha  # type: ignore[attr-defined]
    sys.modules["flash_attn"] = flash_attn
    sys.modules["flash_attn.modules"] = modules
    sys.modules["flash_attn.modules.mha"] = mha
    return True


def main() -> None:
    repo = Path.cwd()
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    if install_flash_attn_fallback():
        print("[unirigflow] flash_attn 不可用，使用内置 PyTorch MHA 兼容实现", flush=True)
    run_py = repo / "run.py"
    if not run_py.is_file():
        print(f"[unirigflow] 找不到 UniRig 入口: {run_py}", file=sys.stderr)
        raise SystemExit(2)
    sys.argv = [str(run_py), *sys.argv[1:]]
    runpy.run_path(str(run_py), run_name="__main__")


if __name__ == "__main__":
    main()
