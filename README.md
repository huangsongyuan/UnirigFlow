# UniRigFlow

> **非官方声明**：UniRigFlow 是第三方编排层，与 VAST-AI（UniRig）、Blender Foundation、DeepSeek 均无关联，也未获其背书。模型权重的商用许可请自行阅读模型卡评估；使用本项目产生的一切风险由使用者自行承担。

把 **UniRig 自动绑定** 和 **Blender 绑定后处理** 串成一条 stdio MCP 流水线：任何支持 MCP 的客户端（Happex、Claude Desktop、DeepSeek Harness 等）挂载后，都能让 Agent 调用 `rig_character` → `postprocess_rig` → 得到 Godot 可用的 GLB。

## 当前状态：M3 分发与社区已实现（PyPI 实际发布与真实 GPU 端到端实测待补）

- ✅ 轻量 MCP Server（fastmcp，stdio），工具：`rig_character` / `postprocess_rig` / `inspect_rig` / `get_job` / `list_jobs` / `cancel_job`
- ✅ workspace 路径白名单（含 symlink 逃逸防护）、输出名清理、子进程封装（无 shell、最小 env、超时、取消、进程组强杀、日志截断）
- ✅ job 记录与单 worker 队列 + 跨进程文件锁（`rig_character(job=true)` → `get_job` / `cancel_job`）
- ✅ Blender 后处理脚本 `src/unirigflow/blender_scripts/fix_rig.py`（导入、单一 root 骨、骨骼改名并同步顶点组、权重归一/阈值/影响数上限/空组清理、导出 GLB、报告 JSON）——在 macOS + Blender 5.2.2 上实测通过
- ✅ `inspect_rig`：纯 Python 解析 GLB（无需 Blender），给出骨骼数、root 骨、最大权重影响数、未加权顶点、越界关节引用；非 GLB 输入（.gltf/.fbx/.obj/伪装后缀）与 Draco/meshopt 压缩 GLB 给出明确提示或警告
- ✅ M1：
  - 固定 UniRig commit `6793c664`、HuggingFace revision `36842e2b`、OPT `facebook/opt-350m` revision `08ab08cc`
  - `scripts/fetch_weights.py`：固定 revision 下载 → size + sha256 校验 → 离线 HF 缓存（`<data_dir>/models/hf`），支持 `--yes`、`--check`、`HF_ENDPOINT`
  - `install.sh`：UniRig 独立 venv（Python 3.11 + 按驱动 CUDA 选择的 torch/spconv/PyG 矩阵，选择逻辑见 `unirigflow.cuda_matrix` 可单测）、固定 commit 源码 checkout、可选 `--with-flash-attn`（默认不装，失败不致命）、`--with-weights`；`--dry-run` 只打印平台/GPU/CUDA 矩阵与固定版本计划，不安装不下载
  - `rig_character`：真实 5 阶段 UniRig 推理（extract → 骨架预测 → extract → 蒙皮预测 → merge），临时文件 + 原子替换输出 `workspace/out/<name>_rigged.glb`，附日志、超时/取消与失败提示
  - `scripts/make_sample.py` 示例模型生成器、`scripts/smoke.sh` 端到端冒烟、`@pytest.mark.gpu` 集成测试（默认跳过）
- ✅ M2 健壮性：
  - MCP progress 通知：`rig_character` / `postprocess_rig` 同步调用时，在阶段切换、进程心跳与完成时发送 progress（客户端带 progress token 时生效）；`job=true` 时 progress 同时持久化在 job 记录里（用 `get_job` 查看）并通过 session 级 MCP log 通知（`notifications/message`，logger `unirigflow`）实时推送，客户端用 log handler 接收
  - GPU 串行锁：所有 `rig_character` / `postprocess_rig` 先获取 `<data_dir>/locks/heavy.lock`（跨进程），等待时响应取消；超时由 `UNIRIGFLOW_RIG_TIMEOUT` / `UNIRIGFLOW_POST_TIMEOUT` 控制
  - 日志与 job 轮转：自动清理超过保留数量/天数的 rig 日志与 job 记录（默认 50 个 / 200 条、14 天，可配置）；`doctor` 输出当前数量与保留策略
  - 客户端接入配置（`config/claude_desktop_config.json.example` 的 command/args、`config/dsh_patch.yml`）已用真实 stdio 子进程测试；WSL2 + NVIDIA 完整流程见 [docs/wsl.md](docs/wsl.md)
- ✅ M3 分发与社区：
  - 打包元数据（`project.urls`、classifiers、随包附带 `LICENSE` / `THIRD_PARTY_NOTICES.md`）；`uv build` 生成 sdist + wheel，CI 会构建、用 `scripts/check_dist.py` 校验内容（不含权重/Blender/venv），再在干净 venv 安装 wheel 并用 `scripts/verify_install.py` 启动真实 stdio 子进程调用工具
  - CI 测试矩阵覆盖 Python 3.11 / 3.12 / 3.13，使用 `pytest-cov` 输出分支覆盖率（3.12 上传 `coverage.xml`），打包与干净安装校验独立为 `package` job；Blender 后处理用例覆盖 add_root=always/never、rename=keep、max_influences/weight_threshold 边界与无 armature 输入
  - `.github/workflows/release.yml`：推送 `v*` tag 时校验版本、跑 lint/测试/打包校验、创建只含 wheel + sdist 的 GitHub Release；可选 PyPI trusted publishing（`PUBLISH_TO_PYPI=true`）；流程见 [docs/releasing.md](docs/releasing.md)
  - 客户端接入文档 [docs/clients.md](docs/clients.md)、uvx 配置示例 [config/uvx_config.json.example](config/uvx_config.json.example)、信息性薄清单 `plugin/manifest.json`
  - macOS postprocess-only 路径：[docs/macos-postprocess.md](docs/macos-postprocess.md)
  - `install.ps1` 重写为 WSL2 引导（`-Distro` / `-InstallWsl` / `-Run` / `-NoWeights`，`wslpath` 转换路径）
  - 社区文件：`CONTRIBUTING.md`、`SECURITY.md`、issue 表单模板、PR 模板
  - GPU 实机验收准备：[docs/gpu-validation.md](docs/gpu-validation.md)、`scripts/validate_gpu.sh`（doctor → 权重校验 → GPU 测试 → smoke → 采集报告）、`scripts/collect_env.py`；CI 增加 Windows job 静态解析 `install.ps1`；`CHANGELOG.md` 与 `.github/release.yml`
- ⏳ **待办（需要账号或硬件）**：
  - PyPI 实际发布与 `v*` tag 的 GitHub Release 需要维护者账号配置（Trusted Publisher / 手动 `uv publish`），当前仓库只包含配置、工作流与本地校验，PyPI 上可能尚未有包；发布前可先用仓库 venv 或本地构建的 wheel
  - 真实 GPU 端到端验证：未在 Linux/WSL2 + NVIDIA 上实跑 `install.sh`、`smoke.sh`、GPU 集成测试与真实推理；实测矩阵与结果见 [docs/install-matrix.md](docs/install-matrix.md)
  - `install.ps1` 未在 Windows 实机执行（本机无 `pwsh`）；`docs/wsl.md` 的 Windows + WSL2 实机复核同样待补
- macOS / 无 GPU：Server、inspect 与 Blender 后处理可用（见 [docs/macos-postprocess.md](docs/macos-postprocess.md)）；`rig_character` 返回 `GPU_UNAVAILABLE`

规划见 [PLAN.md](PLAN.md)，安装决策、固定版本与依赖矩阵见 [docs/install-matrix.md](docs/install-matrix.md)，GPU 实机验证见 [docs/gpu-validation.md](docs/gpu-validation.md)，WSL2 指南见 [docs/wsl.md](docs/wsl.md)，客户端接入见 [docs/clients.md](docs/clients.md)，发布流程见 [docs/releasing.md](docs/releasing.md)，变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 工具

| 工具 | 作用 | 状态 |
|---|---|---|
| `rig_character(model_path, output_name?, seed?, job?)` | 调用 UniRig 推理，输出 `workspace/out/<name>_rigged.glb`；同步调用发送 MCP progress，`job=true` 立即返回 `job_id` | M1 已实现（需 Linux/WSL2 + NVIDIA + 已安装后端与权重） |
| `postprocess_rig(rigged_path, output_name?, options?)` | `blender --background --python fix_rig.py`，输出 `workspace/out/<name>_godot.glb` + 报告；同步调用发送 MCP progress | 可用（需本机 Blender） |
| `inspect_rig(glb_path)` | 只读检查：骨骼数、root 骨、最大权重影响、未加权顶点、问题列表 | 可用 |
| `get_job(job_id)` / `list_jobs(limit?)` / `cancel_job(job_id)` | 长任务状态（含 progress）/ 最近任务 / 取消 | 可用 |

所有路径都必须在 `UNIRIGFLOW_WORKSPACE`（默认 `<repo>/workspace`）内，且输入扩展名限定为 `.glb/.gltf/.obj/.fbx`。

## 快速开始

### 仅轻量 MCP Server（PyPI / uvx，发布后）

```bash
uvx --from unirigflow unirigflow-mcp
uvx --from unirigflow unirigflow-doctor
```

PyPI 包 / `uvx` 只包含轻量 Server（fastmcp/pydantic）与随包的 Blender 后处理脚本 / UniRig 配置，**不包含**
UniRig 独立 venv、固定 commit 源码、模型权重或 Blender。完整流水线仍按下节用仓库 `install.sh` 安装后端；
macOS 仅后处理见 [docs/macos-postprocess.md](docs/macos-postprocess.md)。若 PyPI 尚未发布，可先从
GitHub Release 下载 wheel（`pip install unirigflow-*.whl`）或直接使用仓库 venv。

### Linux / WSL2 + NVIDIA GPU（完整流水线）

要求：NVIDIA 驱动支持的 CUDA ≥ 11.8（WSL2 需 GPU 透传，`nvidia-smi` 可用）、显存 ≥ 8 GB、Python 3.11（或 `uv`）、git；后处理需要 Blender 4.2+。Windows 用户可先运行 `.\install.ps1 -Run`（`-InstallWsl` 可引导安装 WSL），并阅读 [docs/wsl.md](docs/wsl.md)。

```bash
./install.sh --dry-run              # 可选：先预览平台/GPU/CUDA 依赖矩阵与固定版本（不安装、不下载）
./install.sh --with-weights --yes   # Server venv + UniRig 独立 venv + 固定 commit 源码 + 权重（约 5.5 GiB）
.venv/bin/unirigflow-doctor         # 环境体检（gpu / blender / commit / weights）
.venv/bin/python scripts/fetch_weights.py --check   # 仅校验权重 sha256
./scripts/smoke.sh                  # 示例模型跑 rig_character → postprocess_rig → inspect_rig
UNIRIGFLOW_RUN_GPU_TESTS=1 .venv/bin/python -m pytest tests/test_gpu_integration.py -m gpu -s
.venv/bin/unirigflow-mcp            # 启动 stdio MCP Server
```

- 视频/网络受限时可先 `HF_ENDPOINT=https://hf-mirror.com ./install.sh --with-weights --yes`，或先安装再运行
  `HF_ENDPOINT=https://hf-mirror.com .venv/bin/python scripts/fetch_weights.py --yes`。
- `--with-flash-attn` 仅在需要时尝试（需 nvcc，编译较慢）；默认不装，运行时使用内置 PyTorch MHA 兼容实现。
- 无头环境蒙皮体素化报 OpenGL/EGL 错误时，可试 `UNIRIGFLOW_SKIN_BACKEND=open3d`。
- 依赖安装失败不会破坏轻量 Server venv，可修复后重跑 `./install.sh`；后端未就绪时可 `SMOKE_ALLOW_SKIP=1 ./scripts/smoke.sh` 仅跑 doctor。

### 开发 / macOS 仅后处理

完整 macOS 路径（含 uvx 不克隆方式、Blender 安装、端到端示例）见 [docs/macos-postprocess.md](docs/macos-postprocess.md)。

```bash
./install.sh                 # 建轻量 Server venv（macOS 跳过 UniRig 后端；有 NVIDIA GPU 时同时装 UniRig 后端）
.venv/bin/unirigflow-doctor  # 环境体检
.venv/bin/unirigflow-mcp     # 启动 stdio MCP Server
.venv/bin/python -m pytest   # 单元测试；Blender/GPU 集成测试缺失环境时自动跳过
.venv/bin/python scripts/make_sample.py   # 生成示例未绑定模型 workspace/sample.glb
```

客户端接入（把 <REPO> 换成本仓库的绝对路径）：

```json
{
  "mcpServers": {
    "unirigflow": {
      "command": "<REPO>/.venv/bin/python",
      "args": ["-m", "unirigflow.server"],
      "env": {
        "UNIRIGFLOW_WORKSPACE": "<REPO>/workspace",
        "UNIRIGFLOW_RIG_TIMEOUT": "1800"
      }
    }
  }
}
```

- DeepSeek Harness：见 `config/dsh_patch.yml`
- Claude Desktop：见 `config/claude_desktop_config.json.example`
- PyPI / uvx（只启动轻量 Server）：见 `config/uvx_config.json.example`
- 完整客户端说明（含 Claude Desktop / DSH / 通用 stdio）：见 [docs/clients.md](docs/clients.md)
- WSL2（Windows 客户端连 WSL 内 Server）：见 `docs/wsl.md`
- 上述客户端片段的 `command/args/env` 已通过真实 stdio 子进程测试（`tests/test_client_configs.py`）
- 用 `uvx --from . unirigflow-mcp`、安装后的 `unirigflow-mcp`，或发布后 `uvx --from unirigflow unirigflow-mcp` 同样可用。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `UNIRIGFLOW_WORKSPACE` | 仓库内 `workspace/`，否则 `~/UniRigFlow/workspace` | 路径白名单根目录 |
| `UNIRIGFLOW_DATA_DIR` | `~/.local/share/unirigflow` | UniRig venv、源码、权重、日志、job 状态 |
| `UNIRIGFLOW_BLENDER` | 自动探测 | Blender 可执行文件路径 |
| `UNIRIGFLOW_UNIRIG_PYTHON` | `<DATA_DIR>/unirig-venv/bin/python` | UniRig 独立 venv 的解释器 |
| `UNIRIGFLOW_RIG_TIMEOUT` | `1800` | rig_character 总超时（秒，覆盖全部 5 阶段） |
| `UNIRIGFLOW_POST_TIMEOUT` | `600` | postprocess_rig 超时（秒） |
| `UNIRIGFLOW_INSPECT_TIMEOUT` | `120` | inspect_rig 子进程超时（秒） |
| `UNIRIGFLOW_MAX_INPUT_MB` | `200` | 输入文件大小上限 |
| `UNIRIGFLOW_SKIN_BACKEND` | `pyrender` | 蒙皮体素化后端：`pyrender` 或 `open3d` |
| `HF_ENDPOINT` | `https://huggingface.co` | 仅 `fetch_weights.py` 下载端点（如 `https://hf-mirror.com`） |
| `UNIRIGFLOW_LOG_MAX_FILES` | `50` | 保留的 UniRig 日志文件数上限（超出删除最旧的） |
| `UNIRIGFLOW_LOG_MAX_AGE_DAYS` | `14` | UniRig 日志最长保留天数 |
| `UNIRIGFLOW_JOB_MAX_FILES` | `200` | 保留的 job 记录数上限 |
| `UNIRIGFLOW_JOB_MAX_AGE_DAYS` | `14` | job 记录最长保留天数 |
| `UNIRIGFLOW_RUN_GPU_TESTS` | 未设置 | 设为 `1` 才运行 `@pytest.mark.gpu` 测试 |
| `SMOKE_ALLOW_SKIP` | `0` | 设为 `1` 时 `smoke.sh` 在后端未就绪时只跑 doctor 并成功退出 |

## 硬件与许可

- `rig_character` 需要 NVIDIA CUDA GPU（Linux / WSL2）；Windows 原生与 Apple Silicon 不提供绑定推理。
- 本仓库代码 MIT；UniRig（MIT）、Blender（GPL，仅子进程调用，不打包）、模型权重（不随仓库或发行包分发，按固定 revision 拉取）见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 发布与版本流程见 [docs/releasing.md](docs/releasing.md)；贡献指南见 [CONTRIBUTING.md](CONTRIBUTING.md)，安全问题请按 [SECURITY.md](SECURITY.md) 私下报告。
