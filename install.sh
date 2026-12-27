#!/usr/bin/env bash
# UniRigFlow installer (Linux / WSL2 / macOS).
# - creates the lightweight MCP server venv (.venv)
# - on Linux / WSL2 + NVIDIA GPU also installs the isolated UniRig backend:
#   <data_dir>/unirig-venv (Python 3.11 + CUDA-matched torch/spconv/PyG),
#   <data_dir>/unirig/UniRig checked out at the pinned commit and a commit marker.
#   Model weights are NEVER downloaded unless --with-weights is passed.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

USAGE="用法: ./install.sh [--with-flash-attn] [--with-weights] [--yes]
  --with-flash-attn  尝试安装 flash-attn（需要 nvcc；默认不装，缺失时使用内置 PyTorch MHA 兼容实现）
  --with-weights     同时下载并校验固定 revision 的 UniRig 权重（约 5.5 GiB，不进入仓库）
  --yes              与 --with-weights 搭配时跳过交互确认
  -h, --help         显示帮助"

WITH_FLASH_ATTN=0
WITH_WEIGHTS=0
ASSUME_YES=0
for arg in "$@"; do
  case "$arg" in
    --with-flash-attn) WITH_FLASH_ATTN=1 ;;
    --with-weights)    WITH_WEIGHTS=1 ;;
    --yes|-y)          ASSUME_YES=1 ;;
    -h|--help)         printf '%s\n' "$USAGE"; exit 0 ;;
    *) printf '未知参数: %s\n%s\n' "$arg" "$USAGE" >&2; exit 2 ;;
  esac
done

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
CUDA_VERSION=""
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
  HAS_GPU=1
  say "NVIDIA GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1)"
  CUDA_VERSION="$(nvidia-smi 2>/dev/null | sed -n 's/.*CUDA Version: *\([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | head -1 || true)"
  if [ -n "$CUDA_VERSION" ]; then
    say "驱动支持的 CUDA 版本: $CUDA_VERSION"
  else
    warn "无法从 nvidia-smi 输出解析 CUDA Version"
  fi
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

# ---- 5. UniRig backend (isolated venv + pinned source) -----------------------
DATA_DIR="${UNIRIGFLOW_DATA_DIR:-$HOME/.local/share/unirigflow}"
export UNIRIGFLOW_DATA_DIR="$DATA_DIR"
UNIRIG_VENV="$DATA_DIR/unirig-venv"
UNIRIG_REPO_DIR="$DATA_DIR/unirig/UniRig"
UNIRIG_MARKER="$DATA_DIR/unirig/commit.txt"

PINNED_COMMIT="$(.venv/bin/python -c 'from unirigflow.backends.unirig import UNIRIG_COMMIT; print(UNIRIG_COMMIT)')"
PINNED_REPO_URL="$(.venv/bin/python -c 'from unirigflow.backends.unirig import UNIRIG_REPO_URL; print(UNIRIG_REPO_URL)')"

select_cuda_matrix() {
  local ver="$1" major minor
  IFS=. read -r major minor <<< "$ver"
  major="${major:-0}"; minor="${minor:-0}"
  # Sets: TAG TORCH_SPEC TORCHVISION_SPEC SPCONV_SPEC SCATTER_VERSION CLUSTER_VERSION PYG_INDEX
  if [ "$major" -gt 12 ] || { [ "$major" -eq 12 ] && [ "$minor" -ge 6 ]; }; then
    TAG="cu126"
    TORCH_SPEC="torch==2.7.1+cu126"
    TORCHVISION_SPEC="torchvision==0.22.1+cu126"
    SPCONV_SPEC="spconv-cu126==2.3.8"
    SCATTER_VERSION="2.1.2+pt27cu126"
    CLUSTER_VERSION="1.6.3+pt27cu126"
    PYG_INDEX="https://data.pyg.org/whl/torch-2.7.0+cu126.html"
  elif [ "$major" -eq 12 ] && [ "$minor" -ge 4 ]; then
    TAG="cu124"
    TORCH_SPEC="torch==2.6.0+cu124"
    TORCHVISION_SPEC="torchvision==0.21.0+cu124"
    SPCONV_SPEC="spconv-cu124==2.3.8"
    SCATTER_VERSION="2.1.2+pt26cu124"
    CLUSTER_VERSION="1.6.3+pt26cu124"
    PYG_INDEX="https://data.pyg.org/whl/torch-2.6.0+cu124.html"
  elif [ "$major" -eq 12 ] && [ "$minor" -lt 4 ]; then
    TAG="cu121"
    TORCH_SPEC="torch==2.5.1+cu121"
    TORCHVISION_SPEC="torchvision==0.20.1+cu121"
    SPCONV_SPEC="spconv-cu121==2.3.8"
    SCATTER_VERSION="2.1.2+pt25cu121"
    CLUSTER_VERSION="1.6.3+pt25cu121"
    PYG_INDEX="https://data.pyg.org/whl/torch-2.5.0+cu121.html"
  elif [ "$major" -eq 11 ] && [ "$minor" -ge 8 ]; then
    TAG="cu118"
    TORCH_SPEC="torch==2.5.1+cu118"
    TORCHVISION_SPEC="torchvision==0.20.1+cu118"
    SPCONV_SPEC="spconv-cu118==2.3.8"
    SCATTER_VERSION="2.1.2+pt25cu118"
    CLUSTER_VERSION="1.6.3+pt25cu118"
    PYG_INDEX="https://data.pyg.org/whl/torch-2.5.0+cu118.html"
  else
    return 1
  fi
  return 0
}

install_unirig_backend() {
  local tag torch_spec torchvision_spec spconv_spec scatter_version cluster_version pyg_index
  if ! select_cuda_matrix "$CUDA_VERSION"; then
    warn "CUDA $CUDA_VERSION 过旧（需要驱动支持 CUDA >= 11.8）：跳过 UniRig 后端安装；postprocess_rig / inspect_rig 仍可使用"
    return 0
  fi
  tag="$TAG"; torch_spec="$TORCH_SPEC"; torchvision_spec="$TORCHVISION_SPEC"
  spconv_spec="$SPCONV_SPEC"; scatter_version="$SCATTER_VERSION"; cluster_version="$CLUSTER_VERSION"
  pyg_index="$PYG_INDEX"
  say "UniRig 依赖矩阵: CUDA $CUDA_VERSION -> $tag ($torch_spec, $spconv_spec)"

  # -- Python 3.11 (required by bpy==4.2.0 cp311 wheel and pinned torch wheels)
  if [ -x "$UNIRIG_VENV/bin/python" ]; then
    if ! "$UNIRIG_VENV/bin/python" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 11) else 1)' >/dev/null 2>&1; then
      warn "现有 $UNIRIG_VENV 不是 Python 3.11：请删除该目录后重新运行 ./install.sh"
      return 0
    fi
  else
    if command -v python3.11 >/dev/null 2>&1; then
      python3.11 -m venv "$UNIRIG_VENV"
    elif command -v uv >/dev/null 2>&1; then
      uv venv --python 3.11 "$UNIRIG_VENV"
    else
      warn "未找到 python3.11 或 uv：无法创建 UniRig 独立 venv（Python 3.11 是固定依赖）；跳过"
      return 0
    fi
  fi

  local -a pip_cmd
  if command -v uv >/dev/null 2>&1; then
    pip_cmd=(uv pip install --python "$UNIRIG_VENV/bin/python")
  else
    pip_cmd=("$UNIRIG_VENV/bin/python" -m pip install --disable-pip-version-check)
  fi

  say "安装 torch/torchvision ($tag) ..."
  "${pip_cmd[@]}" --index-url "https://download.pytorch.org/whl/$tag" \
    --extra-index-url "https://pypi.org/simple" "$torch_spec" "$torchvision_spec" || return 1

  say "安装 UniRig 公共 Python 依赖 (scripts/requirements/unirig-common.txt) ..."
  "${pip_cmd[@]}" -r "$REPO_ROOT/scripts/requirements/unirig-common.txt" || return 1

  say "安装 $spconv_spec ..."
  "${pip_cmd[@]}" "$spconv_spec" || return 1

  say "安装 PyG 扩展 torch_scatter==$scatter_version torch_cluster==$cluster_version ..."
  "${pip_cmd[@]}" --find-links "$pyg_index" \
    "torch_scatter==$scatter_version" "torch_cluster==$cluster_version" || return 1

  if [ "$WITH_FLASH_ATTN" = "1" ]; then
    if command -v nvcc >/dev/null 2>&1; then
      say "尝试安装 flash-attn（--with-flash-attn，需要编译，可能较慢）..."
      if "${pip_cmd[@]}" --no-build-isolation "flash-attn==2.7.4.post1"; then
        say "flash-attn 已安装"
      else
        warn "flash-attn 安装失败：不影响使用，运行时将回退到内置 PyTorch MHA 兼容实现"
      fi
    else
      warn "未找到 nvcc：跳过 flash-attn（运行时使用内置 PyTorch MHA 兼容实现）"
    fi
  fi

  # -- Pinned UniRig source checkout
  if [ ! -d "$UNIRIG_REPO_DIR/.git" ]; then
    if ! command -v git >/dev/null 2>&1; then
      warn "未找到 git：无法克隆 UniRig 源码到 $UNIRIG_REPO_DIR"
      return 0
    fi
    say "克隆 UniRig 源码 -> $UNIRIG_REPO_DIR"
    mkdir -p "$(dirname "$UNIRIG_REPO_DIR")"
    git clone --filter=blob:none --no-checkout "$PINNED_REPO_URL" "$UNIRIG_REPO_DIR" || return 1
  fi
  say "checkout 固定 commit ${PINNED_COMMIT:0:12} ..."
  if ! git -C "$UNIRIG_REPO_DIR" fetch --depth 1 origin "$PINNED_COMMIT" 2>/dev/null; then
    git -C "$UNIRIG_REPO_DIR" fetch origin || return 1
  fi
  git -C "$UNIRIG_REPO_DIR" checkout --force --detach "$PINNED_COMMIT" || return 1
  git -C "$UNIRIG_REPO_DIR" clean -fd >/dev/null 2>&1 || true
  local actual
  actual="$(git -C "$UNIRIG_REPO_DIR" rev-parse HEAD)"
  if [ "$actual" != "$PINNED_COMMIT" ]; then
    warn "UniRig HEAD ($actual) 与固定 commit ($PINNED_COMMIT) 不一致"
    return 1
  fi
  mkdir -p "$(dirname "$UNIRIG_MARKER")"
  printf '%s\n' "$PINNED_COMMIT" > "$UNIRIG_MARKER.tmp"
  mv "$UNIRIG_MARKER.tmp" "$UNIRIG_MARKER"
  say "UniRig 源码已固定: $actual"

  if [ "$WITH_WEIGHTS" = "1" ]; then
    say "下载并校验 UniRig 权重（不进仓库；约 5.5 GiB；模型卡标注 license: mit）..."
    if [ "$ASSUME_YES" = "1" ]; then
      if ! .venv/bin/python scripts/fetch_weights.py --yes; then
        warn "权重下载未完成；可稍后重跑: .venv/bin/python scripts/fetch_weights.py --yes"
      fi
    else
      if ! .venv/bin/python scripts/fetch_weights.py; then
        warn "权重下载未完成；可稍后重跑: .venv/bin/python scripts/fetch_weights.py --yes"
      fi
    fi
  fi
  return 0
}

if [ "$PLATFORM" = "macos" ]; then
  warn "macOS：不安装 UniRig 推理后端；本机可用 postprocess_rig / inspect_rig"
elif [ "$HAS_GPU" = "1" ]; then
  if [ -z "$CUDA_VERSION" ]; then
    warn "无法确定 CUDA 版本：跳过 UniRig 后端安装"
  elif ! install_unirig_backend; then
    warn "UniRig 后端安装未完成（见上方错误）。修复网络/依赖后可重新运行 ./install.sh；MCP Server 与 Blender 后处理不受影响"
  fi
else
  warn "无 NVIDIA GPU：跳过 UniRig 后端；如为 WSL2，请确认已透传 GPU（nvidia-smi 可用）"
fi

# ---- 6. doctor ---------------------------------------------------------------
.venv/bin/python -m unirigflow.doctor
say "完成。启动 MCP Server: .venv/bin/unirigflow-mcp"
