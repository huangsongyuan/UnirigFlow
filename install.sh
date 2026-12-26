#!/usr/bin/env bash
# UniRigFlow installer (Linux / WSL2 / macOS).
# M0: environment checks + lightweight MCP server venv.
# M1 adds the UniRig backend (CUDA dependency matrix) and weight fetching.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

say()  { printf '==> %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }

# ---- 1. platform -----------------------------------------------------------
PLATFORM="unknown"
case "$(uname -s)" in
  Linux)  PLATFORM="linux" ;;
  Darwin) PLATFORM="macos" ;;
esac
if [ "$PLATFORM" = "linux" ] && grep -qi microsoft /proc/version 2>/dev/null; then
  PLATFORM="wsl2"
fi
say "平台: $PLATFORM ($(uname -m))"

# ---- 2. GPU ----------------------------------------------------------------
HAS_GPU=0
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
  HAS_GPU=1
  say "NVIDIA GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1)"
else
  warn "未检测到 NVIDIA GPU / 驱动（rig_character 需要 CUDA GPU）"
fi

# ---- 3. Python + server venv ------------------------------------------------
PYTHON_BIN="${PYTHON:-}"
if [ -z "$PYTHON_BIN" ]; then
  if command -v python3.12 >/dev/null 2>&1; then PYTHON_BIN="python3.12"
  elif command -v python3.11 >/dev/null 2>&1; then PYTHON_BIN="python3.11"
  elif command -v python3 >/dev/null 2>&1; then PYTHON_BIN="python3"
  else echo "需要 Python 3.11+ 或 uv" >&2; exit 1; fi
fi
say "使用 Python: $($PYTHON_BIN --version 2>&1)"

if [ ! -x ".venv/bin/python" ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --python "$PYTHON_BIN" .venv
  else
    "$PYTHON_BIN" -m venv .venv
  fi
fi
if command -v uv >/dev/null 2>&1; then
  uv pip install --python .venv/bin/python -e .
else
  .venv/bin/python -m pip install --upgrade pip >/dev/null
  .venv/bin/python -m pip install -e .
fi
say "MCP Server (轻量 venv) 已安装: .venv"

# ---- 4. Blender --------------------------------------------------------------
if [ -n "${UNIRIGFLOW_BLENDER:-}" ] && [ -x "${UNIRIGFLOW_BLENDER}" ]; then
  say "Blender: $UNIRIGFLOW_BLENDER"
elif command -v blender >/dev/null 2>&1; then
  say "Blender: $(command -v blender)"
elif [ "$PLATFORM" = "macos" ] && [ -x "/Applications/Blender.app/Contents/MacOS/Blender" ]; then
  say "Blender: /Applications/Blender.app/Contents/MacOS/Blender"
else
  warn "未找到 Blender（postprocess_rig 需要 Blender 4.2+；可设置 UNIRIGFLOW_BLENDER）"
fi

# ---- 5. UniRig backend (M1) ---------------------------------------------------
if [ "$PLATFORM" = "macos" ]; then
  warn "macOS：不安装 UniRig 推理后端；本机可用 postprocess_rig / inspect_rig"
elif [ "$HAS_GPU" = "1" ]; then
  warn "UniRig 后端（CUDA 依赖矩阵 + 权重拉取）的自动安装将在 M1 提供，当前跳过"
else
  warn "无 NVIDIA GPU：跳过 UniRig 后端；如为 WSL2，请确认已透传 GPU（nvidia-smi 可用）"
fi

# ---- 6. doctor ---------------------------------------------------------------
.venv/bin/python -m unirigflow.doctor
say "完成。启动 MCP Server: .venv/bin/unirigflow-mcp"
