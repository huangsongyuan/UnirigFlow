# M1 交接清单（在 Linux / WSL2 + NVIDIA GPU 机器上完成）

M0 已在 macOS 上完成并验证（42 个测试通过，含 2 个真实 Blender 集成测试）。
你在另一台机器上拉取后，按下面顺序推进 M1。

> **M1 实现状态（已在 Windows 原生开发机完成代码部分，GPU 实测待补）**
> - 已完成：固定版本（UniRig commit `6793c664`、HF revision `36842e2b`、OPT `facebook/opt-350m`）、`scripts/fetch_weights.py`（`--yes` / `--check` / `HF_ENDPOINT`，size+sha256 校验与离线 HF 缓存）、`install.sh` 独立 venv 与 CUDA 依赖矩阵 / 固定 commit clone / 可选 `--with-weights` / flash-attn 兼容回退、`backends/unirig.py` 的 5 阶段 `run_rig` 与 `tools/rig.py` 接入、`scripts/make_sample.py`、`scripts/smoke.sh`、`@pytest.mark.gpu` 集成测试、`docs/install-matrix.md` / README / THIRD_PARTY_NOTICES 更新。
> - 已在本机验证（Windows 原生仅 Python 3.9，项目要求 3.11）：`ruff check .` 通过；全部 Python 文件 AST 解析通过；`install.sh` 与 `scripts/smoke.sh` 的 `bash -n` 通过；`scripts/fetch_weights.py --check` 在空缓存时退出码为 1；示例 GLB 可被 `inspect_glb` 解析；M1 新增/相关 8 个测试文件 79 passed、6 skipped（skipped 均为本机无 torch 的兼容实现测试）；全量 pytest（`--ignore=tests/test_server.py`）仅 7 项失败：6 项 `test_inspect.py` 因本机 Python 3.9 不支持 `zip(strict=...)`（M0 现有代码，3.11 下可用），1 项 `test_blender_postprocess.py` 因本机无 Blender。`tests/test_server.py` 未运行（fastmcp 需要 Python ≥ 3.11）。GPU/Blender 集成测试按预期跳过。
> - 待 Linux/WSL2 + NVIDIA 机器（M2/M3 已完成）：按 [gpu-validation.md](gpu-validation.md) 运行 `./install.sh --with-weights --yes` 与 `./scripts/validate_gpu.sh`（内部包含 `scripts/smoke.sh`、GPU 集成测试与 `scripts/collect_env.py`），把 `workspace/gpu-validation.md` 中的环境表与一行填入 `docs/install-matrix.md` 的“实测状态”表，更新 README/PLAN 状态。

## 1. 新机器首次准备

```bash
git clone <repo> && cd UnirigFlow
./install.sh                      # 检测平台/GPU/Blender，建 .venv（M1 前不装 UniRig 后端）
.venv/bin/unirigflow-doctor       # 应显示 gpu 有 nvidia-smi、blender 路径
.venv/bin/python -m pytest        # blender 测试会自动跑；gpu 标记的用例目前没有
```

## 2. M1 要做的（按依赖顺序）

1. **固定上游版本**（未核实前保持为 `None`，不要跟分支）
   - `src/unirigflow/backends/unirig.py`：填 `UNIRIG_COMMIT`（UniRig 仓库 commit hash）与 `HUGGINGFACE_REPO`。
   - 读 HuggingFace 模型卡，确认权重许可并补到 `THIRD_PARTY_NOTICES.md`。
2. **`scripts/fetch_weights.py`**：固定 revision 下载到 `<data_dir>/models`，逐文件 sha256 校验，要求交互确认或 `--yes`；权重不进仓库、不镜像。
3. **`install.sh` 的 UniRig 独立 venv**（`<data_dir>/unirig-venv` 或仓库内可配置）：
   - 依据 `nvidia-smi` 驱动/CUDA 版本选 torch cuXX wheel → `spconv-cuXXX`+`cumm` → `torch_scatter`（按 torch 版本生成 PyG wheel 索引 URL）。
   - `flash-attn` 默认不装，`--with-flash-attn` 才尝试（需 nvcc），失败给警告不中断。
   - 按 CUDA 变体把锁定依赖放 `scripts/requirements/`，实测过的组合写进 `docs/install-matrix.md`。
   - UniRig 源码 clone 到 `<data_dir>/unirig/UniRig` 并 checkout 固定 commit；推理入口以该 commit 实际存在的脚本为准。
4. **`backends/unirig.py` 的 `run_rig`**：子进程调用固定 commit 的推理入口，list 传参、最小 env、超时 `settings.rig_timeout`、取消、`FileLock(data_dir/"locks"/"heavy.lock")`、日志截断；输出 `workspace/out/<name>_rigged.glb`（先写临时文件再 `atomic_replace`）；随后在 `tools/rig.py` 的 `run_rig` 接入并去掉占位的 `BACKEND_MISSING`。
5. **冒烟**：`scripts/smoke.sh` 用一个小模型跑 `rig_character → postprocess_rig → inspect_rig`；加 `@pytest.mark.gpu` 的最小集成测试（默认跳过）。
6. 把实测通过的（GPU、驱动、CUDA、torch、spconv、torch_scatter、UniRig commit）写进 `docs/install-matrix.md`，并更新 README 状态。

## 3. 不要做的事

- 不要把权重、UniRig 源码、Blender 二进制或任何 venv 提交进仓库。
- 不要让 `rig_character` / `postprocess_rig` 以外的代码路径接触 workspace 之外的路径；新加文件读写一律走 `safety.resolve_in_workspace`。
- 不要用 `shell=True` 拼命令。

## 4. 现有约定（改代码前看一眼）

- 错误统一抛 `ToolError(code, message, hint=..., log_tail=...)`，`str()` 形如 `[CODE] message — hint`。
- 工具返回 dict；长任务用 `ctx.jobs.submit / run_now` 包一层，参数/结果必须可 JSON 序列化。
- 重活（UniRig/Blender）都要拿 `heavy.lock`，等待时传 `cancel_event`。
- 测试：单元测试不带 GPU/Blender；Blender 用例标 `@pytest.mark.blender`（无 Blender 自动跳过），GPU 用例标 `@pytest.mark.gpu`。
- 改完跑 `.venv/bin/ruff check .` 与 `.venv/bin/python -m pytest`。
