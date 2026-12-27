# Changelog

本项目的变更记录遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。首个正式发布版本号计划为 `0.1.0`。

> UniRigFlow 是非官方项目，与 VAST-AI（UniRig）、Blender Foundation 等无关联。

## [Unreleased]

### Added

- 轻量 stdio MCP Server（fastmcp）：工具 `rig_character` / `postprocess_rig` / `inspect_rig` /
  `get_job` / `list_jobs` / `cancel_job`，以及 `unirigflow-doctor` 环境体检命令。
- workspace 路径白名单（含 symlink 逃逸防护）、输出名清理、无 shell 子进程封装（超时、取消、
  进程组终止、日志截断、心跳）。
- job 记录与单 worker 队列、跨进程 GPU 串行锁（`heavy.lock`）、MCP progress 通知与 job 进度持久化。
- 日志与 job 记录轮转（默认保留 50 个日志 / 200 条 job，14 天，可通过环境变量调整）。
- UniRig 后端：固定 UniRig commit `6793c664`、HuggingFace `VAST-AI/UniRig` revision `36842e2b`、
  OPT `facebook/opt-350m` revision `08ab08cc`；`scripts/fetch_weights.py` 固定 revision 拉取与
  size + sha256 校验；`install.sh` 按 CUDA 版本安装独立 UniRig venv、固定 commit 源码与可选 flash-attn。
- Blender 后处理脚本 `fix_rig.py`（单一 root 骨、骨骼改名、权重清理/归一、影响数上限、导出 GLB 与报告）
  与纯 Python `inspect_rig`（无需 Blender）。
- 分发与社区：PyPI 元数据与 sdist/wheel 构建校验（`scripts/check_dist.py`）、干净安装 stdio 验证
  （`scripts/verify_install.py`）、`release.yml`（tag 触发 GitHub Release 仅含 wheel/sdist，可选 PyPI
  trusted publishing）、`install.ps1` 的 WSL2 引导、客户端接入示例（venv / uvx / WSL / macOS）、
  `CONTRIBUTING.md`、`SECURITY.md`、issue/PR 模板、信息性 `plugin/manifest.json`。
- GPU 实机验收准备：`docs/gpu-validation.md`、`scripts/validate_gpu.sh`、`scripts/collect_env.py`；
  CI 增加 Windows job 静态解析 `install.ps1`（Windows PowerShell 5.1 与 PowerShell 7）。
- 无 GPU 可测的增强：`rig_character(job=true)` 通过 session 级 MCP log 通知（`notifications/message`，
  logger `unirigflow`）实时推送进度；CUDA 依赖矩阵提取为 `unirigflow.cuda_matrix` 并支持
  `./install.sh --dry-run` 预览；`inspect_rig` 对 .gltf/.fbx/.obj 与伪装后缀的 GLB、Draco/meshopt
  压缩 GLB 给出明确提示/警告（输出新增 `extensions_used` / `compressed` 字段）。
- CI 测试矩阵覆盖 Python 3.11 / 3.12 / 3.13，加入 `pytest-cov` 分支覆盖率与 `coverage.xml` 上传，
  打包/干净安装校验拆为独立 `package` job；扩充 Blender 后处理边界用例，并排除 glTF 导入器生成的
  骨骼自定义形状辅助网格，避免误报未加权顶点。

### Documentation

- `README.md`、`PLAN.md`、`THIRD_PARTY_NOTICES.md`（非官方声明、固定版本表、不分发声明）、
  `docs/install-matrix.md`、`docs/wsl.md`、`docs/clients.md`、`docs/macos-postprocess.md`、
  `docs/gpu-validation.md`、`docs/releasing.md`。

### Known limitations

- 真实 NVIDIA GPU 上的 `install.sh`、`smoke.sh`、GPU 集成测试与 5 阶段推理尚未实机验证（见
  `docs/install-matrix.md` 与 `docs/gpu-validation.md`）。
- `install.ps1` 与 `docs/wsl.md` 的 `wsl.exe` 客户端片段未在 Windows 实机执行验证。
- PyPI 实际发布与 `v*` tag 的 GitHub Release 需维护者账号操作（见 `docs/releasing.md`）。
- macOS 无 NVIDIA CUDA：只支持 `postprocess_rig` / `inspect_rig`，`rig_character` 返回 `GPU_UNAVAILABLE`。

[Unreleased]: https://github.com/huangsongyuan/UnirigFlow/commits/main
