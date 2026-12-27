# UniRigFlow 项目规划

> 非官方编排层：UniRig 自动绑定 + Blender 后处理，通过 stdio MCP 提供给任意 MCP 客户端。
> 与 VAST-AI（UniRig）、Blender Foundation、DeepSeek 均无关联。

## 1. 定位与非目标

- **是什么**：一个本地 stdio MCP Server + 安装脚本 + Blender 后处理脚本，把 "自动绑定 → 修复 → 导出 Godot 可用 GLB" 做成两个工具调用。
- **不是什么**：不是 Blender 插件，不是某个客户端的专属插件，不是托管服务，不打包 UniRig 源码/权重/Blender 二进制。
- **分发形态**：git clone 仓库（带 install 脚本），或 `uvx --from unirigflow unirigflow-mcp`（M3，仅启动轻量 Server，重依赖由 install 脚本装到独立 venv；PyPI 实际发布待维护者账号操作）。

## 2. 架构决策

1. **进程隔离**：Server 与 UniRig 依赖分开。Server venv 只装 fastmcp/pydantic（无 torch）；UniRig 在独立 venv（`~/.local/share/unirigflow/unirig-venv`）里跑，通过子进程调用固定 commit 的 UniRig 推理入口。Blender 通过 `blender --background --python` 子进程调用。
   - 好处：重依赖翻车不影响 Server 启动；macOS 可运行 postprocess-only；子进程边界也让 MIT 代码与 Blender GPL 保持距离。
2. **传输**：stdio 唯一。所有客户端用同一段 `command/args` 配置。
3. **长任务**：工具默认阻塞并发送 MCP progress 通知；同时提供可选 job 模式（`rig_character(..., job=true)` → `get_job(job_id)`），不依赖客户端超时。
4. **GPU 串行**：文件锁保证同一时间只有一个 UniRig 推理，避免显存 OOM。
5. **路径白名单**：所有入参路径 `resolve(strict=True)` 后必须位于 `UNIRIGFLOW_WORKSPACE` 下，拒绝 symlink 逃逸、拒绝 workspace 内可执行文件。

## 3. 仓库结构

```
unirigflow/
├── README.md                  # 首段非官方声明、硬件要求、客户端接入
├── CHANGELOG.md               # 变更记录（Keep a Changelog）
├── LICENSE                    # MIT（本项目代码）
├── THIRD_PARTY_NOTICES.md     # 非官方声明、UniRig MIT、Blender GPL、权重与依赖说明、不分发声明
├── CONTRIBUTING.md            # 贡献指南
├── SECURITY.md                # 安全策略与私下报告
├── pyproject.toml             # 包元数据 + console scripts: unirigflow-mcp / unirigflow-doctor
├── install.sh                 # Linux / WSL2 / macOS
├── install.ps1                # Windows：WSL2 引导（-Distro / -InstallWsl / -Run / -NoWeights）
├── PLAN.md
├── .github/
│   ├── workflows/ci.yml       # lint + pytest + 打包校验 + 干净安装 stdio 验证 + Windows PowerShell 语法解析
│   ├── workflows/release.yml  # tag v*：校验版本/打包校验/GitHub Release/可选 PyPI
│   ├── release.yml            # GitHub Release notes 自动分类配置
│   ├── ISSUE_TEMPLATE/        # bug_report.yml / feature_request.yml / config.yml
│   └── PULL_REQUEST_TEMPLATE.md
├── scripts/
│   ├── fetch_weights.py       # M1：HuggingFace 固定 revision 拉取，校验 sha256，带 --yes
│   ├── check_dist.py          # M3：校验 sdist/wheel 内容与版本，禁止权重/Blender/venv
│   ├── verify_install.py      # M3：干净安装后验证 doctor 与真实 stdio MCP 子进程
│   ├── validate_gpu.sh        # GPU 实机一键验收（doctor → 权重 → GPU 测试 → smoke → 报告）
│   ├── collect_env.py         # 采集 GPU/驱动/torch/spconv/PyG/UniRig/权重/Blender 环境报告
│   ├── doctor.py              # 薄封装，转调 unirigflow.doctor
│   └── smoke.sh               # 冒烟脚本
├── src/unirigflow/
│   ├── server.py              # FastMCP 入口（轻量，MCP progress / job 日志通知桥接）
│   ├── cuda_matrix.py         # CUDA 版本 -> torch/spconv/PyG 依赖矩阵（install.sh 调用，可单测）
│   ├── config.py              # 环境变量与默认值
│   ├── safety.py              # 路径白名单、子进程封装（超时/取消/心跳）
│   ├── jobs.py                # job 存储、progress、GPU 锁使用约定
│   ├── maintenance.py         # 日志与 job 记录轮转
│   ├── doctor.py              # 环境体检（含日志/job 保留状态）
│   ├── tools/rig.py           # rig_character
│   ├── tools/postprocess.py   # postprocess_rig
│   ├── tools/inspect.py       # inspect_rig
│   └── backends/unirig.py     # 适配固定 commit 的 UniRig CLI
│   └── backends/blender.py    # 定位 blender 二进制并调用
│   └── blender_scripts/fix_rig.py # 导入、root 骨、重命名、权重清理、导出 GLB、报告 JSON（随包分发）
├── config/
│   ├── dsh_patch.yml
│   ├── claude_desktop_config.json.example
│   └── uvx_config.json.example  # M3：PyPI / uvx 轻量 Server 配置
├── plugin/manifest.json       # M3：可选信息性薄清单（仅指向仓库/文档，不含代码）
├── tests/                     # 单元测试（无 GPU）；gpu/blender 标记的集成测试
├── docs/
│   ├── install-matrix.md
│   ├── wsl.md                 # WSL2 + NVIDIA 指南与 Windows 客户端接入
│   ├── clients.md             # 客户端接入（venv / uvx / WSL / macOS）
│   ├── macos-postprocess.md   # macOS postprocess-only 路径
│   ├── gpu-validation.md      # Linux/WSL2 + NVIDIA 实机验收步骤与回填
│   └── releasing.md           # 版本、打包校验、tag 发布与 PyPI trusted publishing
└── workspace/                 # gitignore，仅 .gitkeep
```

## 4. 工具契约（草案）

| 工具 | 入参 | 出参（结构化） |
|---|---|---|
| `rig_character` | `model_path`(workspace 内), `output_name?`, `seed?=0`, `job?=false` | `{rigged_path, duration_s, warnings[]}` 或 `{job_id}` |
| `postprocess_rig` | `rigged_path`, `output_name?`, `options?: {root_bone?, rename_scheme?, weight_threshold?}` | `{output_path, report: {bones_added, bones_renamed, weights_cleaned, warnings[]}}` |
| `inspect_rig` | `glb_path` | `{bone_count, root_bones[], max_influences, unweighted_vertices, issues[]}` |
| `get_job` / `cancel_job` | `job_id` | 状态、日志尾部、结果 |

约定：
- 所有输出落在 `workspace/out/`，同名覆盖前先写临时文件再原子重命名。
- 错误分类型返回可操作提示：`INPUT_INVALID` / `BACKEND_MISSING` / `GPU_UNAVAILABLE` / `TIMEOUT` / `PROCESS_FAILED`（附日志末尾 50 行）。
- 输入扩展名白名单以 UniRig 实际支持为准（glb/gltf/obj/fbx），大小上限默认 200 MB，可配置。
- 工具运行期不联网；只有 `fetch_weights.py` 和 install 联网。
- 子进程：list 传参、无 shell、最小化 env、超时 kill、捕获输出截断。

## 5. 安装矩阵（install.sh 决策树）

1. 平台：Linux/WSL2 继续；Windows 原生 → 提示并给出 WSL2 步骤；macOS → 仅装 Server + 配 Blender，跳过 UniRig，`rig_character` 返回 `GPU_UNAVAILABLE`。
2. GPU：`nvidia-smi` → 驱动/CUDA 版本 → 从内置兼容表选 torch cuXX wheel → `spconv-cuXXX`+`cumm` → `torch_scatter`（pyg wheel 索引 URL 按 torch 版本生成）。
3. `flash-attn`：默认不装（需 nvcc + 编译），`--with-flash-attn` 才尝试；失败不致命，给出警告。
4. UniRig：clone 到缓存目录并 checkout 固定 commit；只保留推理所需文件；运行方式以该 commit 的实际入口为准（M1 时确定并写进 `backends/unirig.py`）。
5. Blender：`UNIRIGFLOW_BLENDER` > PATH > 常见安装路径（macOS 的 `/Applications/Blender.app/Contents/MacOS/Blender`、Windows Program Files）。未找到则 postprocess/inspect 不可用，其余正常。
6. 权重：`scripts/fetch_weights.py` 单独执行，固定 HF revision + sha256，缓存到 `~/.local/share/unirigflow/models`，不进仓库。
7. 最后跑 `doctor.py`，输出环境表与退出码。

## 6. 里程碑

- **M0 骨架（无 GPU 可验证）✅ 完成**：仓库骨架、LICENSE/THIRD_PARTY_NOTICES、README 声明、config 示例、`safety.py`+`config.py`+`jobs.py` 与单元测试、Server 能启动并在后端缺失时给出清晰错误、ruff CI。
- **M1 首个可用版本（实现完成；真实 NVIDIA GPU 端到端实测待补）**（交接清单见 docs/m1-todo.md）：固定 UniRig commit / HF revision 与权重 sha256、`scripts/fetch_weights.py`、`install.sh` 的 UniRig 独立 venv 与 CUDA 依赖矩阵、固定 commit 源码 checkout、5 阶段 `rig_character`、示例模型 `scripts/make_sample.py`、`scripts/smoke.sh`、`@pytest.mark.gpu` 集成测试与文档均已实现；验收标准为在 Linux/WSL2 + NVIDIA 端到端跑通 `install.sh → fetch_weights → rig_character → postprocess_rig → GLB`，并把实测组合回填 `docs/install-matrix.md`（当前开发机为 Windows 原生，无可用 CUDA，尚未实测）。
- **M2 健壮性（无 GPU 可验证项已完成并测试；WSL 实机 / 真实 GPU 复核随 M1 待补）**：job 模式 + progress（同步调用 MCP progress 通知，job 记录保存 progress）、GPU 串行锁（`heavy.lock`）、超时/取消、`doctor.py`（新增日志/job 保留状态）、WSL 指南（`docs/wsl.md`）、DSH / Claude Desktop 配置片段用真实 stdio 子进程测试、日志与 job 记录轮转（数量 + 天数上限）。
- **M3 分发与社区（无账号/硬件可验证项已完成；PyPI 实际发布与 tag Release 待维护者操作）**：包元数据与 sdist/wheel 内容校验（`scripts/check_dist.py`）、干净安装后真实 stdio 验证（`scripts/verify_install.py`）、CI 打包校验步骤、`release.yml`（校验 tag 与版本一致、GitHub Release 仅 wheel/sdist、可选 PyPI trusted publishing 由 `PUBLISH_TO_PYPI=true` 控制）、`docs/releasing.md`、`install.ps1` WSL 引导（`-Distro` / `-InstallWsl` / `-Run` / `-NoWeights`，`wslpath`、检测发行版、可选直接运行 `install.sh`）、`CONTRIBUTING.md` / `SECURITY.md` / issue 表单 / PR 模板、`docs/clients.md` + `config/uvx_config.json.example`、`docs/macos-postprocess.md`、可选信息性 `plugin/manifest.json`（仅指向仓库）。PyPI 包发布与 `v*` release 需维护者账号（见 docs/releasing.md）；`install.ps1` / WSL 实机与真实 GPU 验证仍待对应环境。
- **明确不做**：原生 Windows CUDA、FBX 专属优化、自动 LOD、Godot 工程导入测试。

## 7. 测试与 CI

- CI（ubuntu，无 GPU）：Python 3.11 / 3.12 / 3.13 测试矩阵（`pytest-cov` 分支覆盖率，3.12 跑 ruff 并上传
  `coverage.xml`）；独立 `package` job 执行 `uv build` 构建 sdist/wheel + `scripts/check_dist.py` 内容校验 +
  干净 venv 安装 wheel + `scripts/verify_install.py` 启动真实 stdio 子进程。
- Blender 后处理集成用例（无 Blender 自动跳过）：默认流程、`add_root=always/never`、`rename=keep`、
  `max_influences`/`weight_threshold` 上限、报告 JSON 持久化、无 armature 导出与无效 GLB 失败清理。
- CI（windows-latest，无 WSL 依赖）：检查 `install.ps1` UTF-8 BOM，并用 Windows PowerShell 5.1 与 PowerShell 7
  的 AST 解析器验证语法；WSL 实际执行仍待 Windows 实机。
- 集成测试标记 `@pytest.mark.gpu` / `@pytest.mark.blender`，本地或带 Blender 的容器里手动跑。
- 端到端冒烟脚本 `scripts/smoke.sh`，用示例模型跑通全链路（真实 GPU 实测待补）。

## 8. 许可与合规检查清单

- [x] LICENSE = MIT，版权人 "UniRigFlow contributors"
- [x] THIRD_PARTY_NOTICES.md 列 UniRig（MIT + commit 链接）、Blender（GPL-2.1+，未分发、仅子进程调用）、权重（不随仓库分发，商用自评）、主要依赖许可、固定版本表与不分发声明
- [x] README 顶部显眼声明非官方、无关联
- [x] 仓库 .gitignore 排除 workspace 产物、权重、venv
- [x] 不打包、不镜像任何模型权重文件（`scripts/check_dist.py` 在 CI/发布中校验）

## 9. 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `UNIRIGFLOW_WORKSPACE` | checkout 时 `<repo>/workspace`，否则 `~/UniRigFlow/workspace` | 路径白名单根 |
| `UNIRIGFLOW_BLENDER` | 自动探测 | blender 可执行文件 |
| `UNIRIGFLOW_DATA_DIR` | `~/.local/share/unirigflow` | venv、权重、日志、job 状态 |
| `UNIRIGFLOW_RIG_TIMEOUT` | 1800 | 秒（覆盖 UniRig 全部 5 阶段） |
| `UNIRIGFLOW_LOG_MAX_FILES` / `UNIRIGFLOW_LOG_MAX_AGE_DAYS` | 50 / 14 | rig 日志保留数量 / 天数 |
| `UNIRIGFLOW_JOB_MAX_FILES` / `UNIRIGFLOW_JOB_MAX_AGE_DAYS` | 200 / 14 | job 记录保留数量 / 天数 |
| `UNIRIGFLOW_POST_TIMEOUT` | 600 | 秒 |
| `UNIRIGFLOW_INSPECT_TIMEOUT` | 120 | 秒 |
| `UNIRIGFLOW_SKIN_BACKEND` | `pyrender` | 蒙皮体素化后端：`pyrender` 或 `open3d` |
| `HF_ENDPOINT` | `https://huggingface.co` | 仅 `fetch_weights.py` 下载端点（如 `https://hf-mirror.com`） |
| `UNIRIGFLOW_RUN_GPU_TESTS` | 未设置 | 设为 `1` 才运行 `@pytest.mark.gpu` 测试 |
| `SMOKE_ALLOW_SKIP` | `0` | 设为 `1` 时 `smoke.sh` 在后端未就绪时只跑 doctor 并成功退出 |
