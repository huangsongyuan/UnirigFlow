#!/usr/bin/env bash
# End-to-end smoke test (M1). For M0 it only checks that the server imports and the
# doctor runs.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
PY="${PYTHON:-$REPO_ROOT/.venv/bin/python}"
[ -x "$PY" ] || { echo "未找到 $PY，请先运行 ./install.sh"; exit 1; }
"$PY" -m unirigflow.doctor
echo "== M0 冒烟通过（端到端绑定链路在 M1 加入）=="
