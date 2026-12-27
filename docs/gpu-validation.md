# GPU 实机验证指南（Linux / WSL2 + NVIDIA）

本指南用于在一台有 NVIDIA GPU 的 Linux 或 WSL2 机器上，一次性完成 UniRig 后端的实机验收，
并把可复现的实测结果回填到 [install-matrix.md](install-matrix.md)。当前开发机为 macOS（无 NVIDIA GPU），
所以 GPU 推理与 WSL 实机路径仍待此步骤完成。

## 0. 前置条件

| 项目 | 要求 |
|---|---|
| 系统 | Linux x86_64 或 Windows 的 WSL2（Ubuntu 22.04 / 24.04） |
| GPU / 驱动 | NVIDIA，驱动支持 CUDA ≥ 11.8，显存 ≥ 8 GB；WSL2 需 GPU 透传（WSL 内 `nvidia-smi` 可用） |
| 磁盘 | 约 15 GB 可用（权重约 5.5 GiB + 独立 venv + torch/spconv/PyG） |
| 软件 | `git`、Python 3.11+ 或 `uv`（UniRig 独立 venv 固定用 Python 3.11，可用 `uv` 自动创建） |
| 后处理 | Blender 4.2+（Linux 版；可执行文件路径用 `UNIRIGFLOW_BLENDER` 指定） |
| 网络 | 安装与首次拉权重需要访问 PyPI / download.pytorch.org / data.pyg.org / HuggingFace（可用 `HF_ENDPOINT=https://hf-mirror.com`） |

- **WSL2**：先阅读 [wsl.md](wsl.md)，代码放在 WSL 的 Linux 文件系统（例如 `~/projects/UnirigFlow`），不要放 `/mnt/c/...`。
- Windows 客户端（可选）：在 Windows PowerShell 中运行 `.\install.ps1 -Run` 可自动进入 WSL 执行安装。

## 1. 安装

```bash
git clone git@github.com:huangsongyuan/UnirigFlow.git
cd UnirigFlow
./install.sh --dry-run               # 先确认 CUDA 版本选中的矩阵（cu126 / cu124 / cu121 / cu118）
./install.sh --with-weights --yes
```

`install.sh` 会：

1. 创建轻量 Server venv（`.venv`）；
2. 根据 `nvidia-smi` 的 CUDA 版本选择 torch / spconv / PyG 矩阵（见 [install-matrix.md](install-matrix.md)）；
3. 在 `<data_dir>/unirig-venv` 创建 Python 3.11 独立 venv，并 checkout 固定 commit 的 UniRig 源码；
4. 下载并校验固定 revision 的 3 个权重文件（不进仓库）；
5. 输出 `unirigflow-doctor` 报告。

安装失败不会破坏轻量 Server venv；修复网络/依赖后可重复运行 `./install.sh`。

## 2. 一键验收

```bash
./scripts/validate_gpu.sh
```

脚本按顺序执行并遇错即停：

1. `.venv/bin/python -m unirigflow.doctor`
2. `.venv/bin/python scripts/fetch_weights.py --check`（完整 sha256 校验）
3. `UNIRIGFLOW_RUN_GPU_TESTS=1 .venv/bin/python -m pytest tests/test_gpu_integration.py -m gpu -s`
4. `./scripts/smoke.sh`（示例模型 `rig_character → postprocess_rig → inspect_rig`）
5. `.venv/bin/python scripts/collect_env.py --output workspace/gpu-validation.md`

预期结果：

- `doctor`：`gpu` 显示显卡名与显存；`unirig : ready`；`commit : installed=6793c6640ff01c8fb389f3993434124bb43d2933`；
  `weights : present`；`tools : inspect_rig=yes, postprocess_rig=yes, rig_character=yes`。
- `fetch_weights.py --check`：退出码 0。
- GPU 集成测试：全部通过（首次可能因加载权重耗时较长）。
- `smoke.sh`：最后输出 `[smoke] PASS` 与 `== M1 冒烟通过 ==`。
- `workspace/gpu-validation.md`：包含环境表、可填入 `docs/install-matrix.md` 的一行、doctor 警告与原始 JSON。

也可以分步执行：

```bash
.venv/bin/unirigflow-doctor
.venv/bin/python scripts/fetch_weights.py --check
UNIRIGFLOW_RUN_GPU_TESTS=1 .venv/bin/python -m pytest tests/test_gpu_integration.py -m gpu -s
./scripts/smoke.sh
.venv/bin/python scripts/collect_env.py --output workspace/gpu-validation.md
```

`scripts/collect_env.py` 只读取本地版本/状态（GPU、驱动 CUDA、torch 变体、torchvision/spconv/cumm/
torch_scatter/torch_cluster/flash_attn、UniRig commit、权重、Blender、工具模式），不会下载或输出密钥。

## 3. 回填实测结果

1. 把 `workspace/gpu-validation.md` 的环境表与一行填入 [install-matrix.md](install-matrix.md) 的「实测状态」表
   （`install.sh` / `smoke.sh` 两列填实际结果 `pass` / `fail`；失败时附上原因或日志位置）。
2. 更新 `README.md` 当前状态（去掉「待真实 GPU 验证」中已完成的部分）与 `PLAN.md` 的 M1/M2 说明。
3. 如果实测发现文档/CUDA 矩阵/权重 sha256 与实际不符，优先修正代码与文档并提交；不要只改结果表。
4. 运行 `.venv/bin/ruff check .` 与 `.venv/bin/python -m pytest`，提交并推送。

## 4. Windows / WSL2 额外检查（可选）

在有 Windows 的机器上：

```powershell
# 1) 在仓库根目录执行；-NoWeights 可跳过 5.5 GiB 权重下载（如果已下载过）
.\install.ps1 -Run

# 2) 检查 install.ps1 语法（Windows PowerShell 5.1）
$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PWD "install.ps1"), [ref]$null, [ref]$errors) | Out-Null
$errors
```

然后按 [wsl.md](wsl.md) 第 6 节把 `wsl.exe` 片段加入 Windows 版 Claude Desktop，确认：
工具列表出现 6 个工具、`list_jobs` 返回空列表、`postprocess_rig` 能在 WSL 内找到 Linux Blender、
`rig_character` 能跑通示例模型。把结果补充到本文件或 `docs/install-matrix.md`。

## 5. 验收通过之后

- 走 [releasing.md](releasing.md) 发布：`CHANGELOG.md` 把 `[Unreleased]` 改为 `0.1.0`，
  打 `v0.1.0` tag 触发 `release.yml` 创建 GitHub Release；按需配置 PyPI Trusted Publisher 并设置
  `PUBLISH_TO_PYPI=true` 发布到 PyPI。
- 发布后用干净环境验证 `uvx --from unirigflow unirigflow-mcp`。

## 6. 常见问题

| 现象 | 处理 |
|---|---|
| `doctor` 显示 `GPU_UNAVAILABLE` | 确认在 Linux/WSL2 内运行且 `nvidia-smi` 可用；WSL 需在 Windows 侧装 NVIDIA 驱动并 `wsl --shutdown` 后重开 |
| `install.sh` 提示 CUDA < 11.8 或无 `python3.11` | 升级 NVIDIA 驱动；用 `uv venv --python 3.11` 或安装 python3.11 后重跑 |
| 权重校验失败 / 下载中断 | `HF_ENDPOINT=https://hf-mirror.com .venv/bin/python scripts/fetch_weights.py --yes`，再 `--check` |
| 推理 CUDA out of memory | 关闭其他占用显存的程序，显存需 ≥ 8 GB；同一时间只跑一个重任务（`heavy.lock` 会串行化） |
| `flash_attn` 相关警告 | 默认使用内置 PyTorch MHA 兼容实现，可忽略；需要时 `./install.sh --with-flash-attn`（需 nvcc） |
| 蒙皮阶段 OpenGL/EGL 报错 | `UNIRIGFLOW_SKIN_BACKEND=open3d ./scripts/validate_gpu.sh` |
| `doctor` 显示 `postprocess_rig=no` | 安装 Linux Blender 4.2+ 并设置 `UNIRIGFLOW_BLENDER`（WSL 见 [wsl.md](wsl.md) 第 4 节） |
| 任务超时 / 想取消 | `UNIRIGFLOW_RIG_TIMEOUT` / `UNIRIGFLOW_POST_TIMEOUT`；job 模式用 `cancel_job` |
| 需要重新验证环境 | 删除 `<data_dir>/unirig-venv` 或 `<data_dir>/unirig/UniRig` 后重跑 `./install.sh`；权重缓存可保留 |

## 7. 完成清单

- [ ] `./install.sh --with-weights --yes` 成功
- [ ] `./scripts/validate_gpu.sh` 全部通过
- [ ] `workspace/gpu-validation.md` 已生成，环境表与一行已填入 `docs/install-matrix.md`
- [ ] README / PLAN 状态已更新并提交推送
- [ ] （如适用）Windows `install.ps1 -Run` 与 `wsl.exe` 客户端配置已验证
- [ ] （如适用）按 `docs/releasing.md` 创建 `v0.1.0` Release / 发布 PyPI
