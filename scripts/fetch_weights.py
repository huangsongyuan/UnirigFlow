#!/usr/bin/env python3
"""Fetch UniRig model weights from HuggingFace (M1).

Weights are never committed to this repository. This script will:
- download a pinned HuggingFace revision into <data_dir>/models,
- verify sha256 for every file,
- require interactive confirmation (or --yes) showing the model card / license.

M0: not implemented yet.
"""

import sys


def main() -> int:
    print(
        "fetch_weights: 权重拉取将在 M1 提供（固定 HuggingFace revision + sha256 校验）。\n"
        "本仓库不会打包或镜像任何模型权重；请在 HuggingFace 上自行阅读模型卡确认许可。",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
