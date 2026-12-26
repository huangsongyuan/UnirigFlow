# 安装矩阵（install.sh 决策树）

> M0 已实现：平台判断、NVIDIA GPU 检测、轻量 Server venv、Blender 探测、doctor。
> M1 将接入：UniRig 独立 venv（torch/spconv/torch_scatter/flash-attn 兼容表）与权重拉取。

| 检测项 | 结果 | 动作 |
|---|---|---|
| 平台 | Linux / WSL2 | 安装 Server venv；有 NVIDIA GPU 时再装 UniRig 后端（M1） |
| 平台 | Windows 原生 | `install.ps1` 只给出 WSL2 引导；原生仅支持 inspect/postprocess |
| 平台 | macOS | Server + Blender 后处理可用；`rig_character` 返回 `GPU_UNAVAILABLE` |
| GPU | `nvidia-smi` 可用 | M1：按驱动/CUDA 版本从兼容表选 torch cuXX wheel → spconv → torch_scatter |
| flash-attn | 默认不装 | `--with-flash-attn` 才尝试（需 nvcc），失败不致命 |
| Blender | `UNIRIGFLOW_BLENDER` > PATH > 常见路径 | 找不到则 postprocess/inspect 不可用，其余正常 |
| 权重 | `scripts/fetch_weights.py` 单独执行 | 固定 HF revision + sha256，缓存到 `<data_dir>/models`，不进仓库 |

## 环境变量速查

| 变量 | 默认 | 说明 |
|---|---|---|
| `UNIRIGFLOW_WORKSPACE` | <repo>/workspace 或 ~/UniRigFlow/workspace | 路径白名单根 |
| `UNIRIGFLOW_DATA_DIR` | ~/.local/share/unirigflow | venv、权重、job、锁 |
| `UNIRIGFLOW_BLENDER` | 自动探测 | Blender 可执行文件 |
| `UNIRIGFLOW_UNIRIG_PYTHON` | <data_dir>/unirig-venv/bin/python | UniRig 独立 venv |
| `UNIRIGFLOW_RIG_TIMEOUT` | 1800 | 秒 |
| `UNIRIGFLOW_POST_TIMEOUT` | 600 | 秒 |
| `UNIRIGFLOW_MAX_INPUT_MB` | 200 | 输入大小上限 |
