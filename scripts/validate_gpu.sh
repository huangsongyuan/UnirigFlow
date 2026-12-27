#!/usr/bin/env bash
# GPU machine validation wrapper (Linux / WSL2 + NVIDIA + installed backend + weights + Blender).
#   ./scripts/validate_gpu.sh
# Runs doctor -> weights --check -> GPU tests -> smoke -> collects env report into workspace/.
# The collected report is meant to be pasted into docs/install-matrix.md.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
PY="${PYTHON:-$REPO_ROOT/.venv/bin/python}"
REPORT="${GPU_REPORT:-$REPO_ROOT/workspace/gpu-validation.md}"

[ -x "$PY" ] || { echo "未找到 $PY，请先运行 ./install.sh --with-weights --yes" >&2; exit 1; }

step() { printf '\n==> %s\n' "$*"; }

step "1/5 unirigflow-doctor"
"$PY" -m unirigflow.doctor

step "2/5 权重 sha256 校验"
if ! "$PY" scripts/fetch_weights.py --check; then
  echo "权重缺失或校验失败：运行 $PY scripts/fetch_weights.py --yes 后重试" >&2
  exit 1
fi

step "3/5 GPU 集成测试"
UNIRIGFLOW_RUN_GPU_TESTS=1 "$PY" -m pytest tests/test_gpu_integration.py -m gpu -s

step "4/5 端到端 smoke"
./scripts/smoke.sh

step "5/5 采集环境报告"
"$PY" scripts/collect_env.py --output "$REPORT"

step "全部通过"
echo "请把 $REPORT 中的环境表与一行填入 docs/install-matrix.md，并更新 README/PLAN 状态。"
