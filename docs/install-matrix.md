# 安装矩阵（install.sh 决策树与固定版本）

> M1 已实现：固定上游 commit / HuggingFace revision、权重拉取与 sha256 校验、UniRig 独立 venv
> （Python 3.11 + 按 CUDA 版本选择的 torch / spconv / PyG）、固定 commit 的 UniRig 源码、flash-attn 可选安装与
> 兼容回退、端到端冒烟脚本。**真实 NVIDIA GPU 上的安装与推理结果尚待实测**（见文末“实测状态”）。

## 决策树

| 检测项 | 结果 | 动作 |
|---|---|---|
| 平台 | Linux / WSL2 | 安装轻量 Server venv（`.venv`）；检测到 NVIDIA GPU 时再安装 UniRig 后端；探测 Blender |
| 平台 | Windows 原生 | `install.ps1` 只给出 WSL2 引导；原生仅支持 inspect / postprocess，`rig_character` 返回 `GPU_UNAVAILABLE` |
| 平台 | macOS | Server + Blender 后处理可用；不安装 UniRig 后端，`rig_character` 返回 `GPU_UNAVAILABLE` |
| GPU | `nvidia-smi -L` 可用 | 从 `nvidia-smi` 解析驱动支持的 CUDA 版本，按下方矩阵选 cuXX wheel |
| GPU | 无 `nvidia-smi` / 无法解析 CUDA / CUDA < 11.8 | 跳过 UniRig 后端（给出警告）；Server、inspect、postprocess 仍可安装/使用 |
| Python (UniRig venv) | 必须 **3.11** | `bpy==4.2.0` 与固定 torch 依赖只提供 cp311 wheel；优先 `python3.11`，否则用 `uv venv --python 3.11`，都没有则跳过后端 |
| flash-attn | 默认不装 | 仅 `--with-flash-attn` 且 `nvcc` 可用时尝试安装 `flash-attn==2.7.4.post1`；失败只警告，运行时回退到内置 PyTorch MHA 兼容实现 |
| Blender | `UNIRIGFLOW_BLENDER` > PATH > 常见路径 | 找不到只影响 postprocess_rig；inspect 仍可用 |
| 权重 | 默认不下载 | 仅 `./install.sh --with-weights`（或单独运行 `scripts/fetch_weights.py`）时下载；固定 revision + size + sha256，缓存到 `<data_dir>/models/hf`，不进仓库 |

`install.sh` 参数：

- `--dry-run`：只检测平台/GPU/CUDA 并打印将选择的依赖矩阵、固定 UniRig commit 与权重计划；不创建 venv、不安装、不下载、不写入数据目录（矩阵选择逻辑在 `unirigflow.cuda_matrix`，有单元测试覆盖）。
- `--with-weights`：安装完成后运行 `scripts/fetch_weights.py`（约 5.5 GiB；不加 `--yes` 时会交互确认）。
- `--yes` / `-y`：与 `--with-weights` 搭配时跳过确认。
- `--with-flash-attn`：尝试编译安装 flash-attn（需要 nvcc；较慢，可选）。
- `-h` / `--help`。

后端安装失败只警告并继续，不会破坏轻量 Server venv：之后可修复网络/依赖重新运行 `./install.sh`，或手动执行 `scripts/fetch_weights.py --yes`。

## 固定上游版本

| 项目 | 固定值 |
|---|---|
| UniRig 仓库 | `https://github.com/VAST-AI-Research/UniRig.git` |
| UniRig commit | `6793c6640ff01c8fb389f3993434124bb43d2933`（克隆到 `<data_dir>/unirig/UniRig`，版本标记 `<data_dir>/unirig/commit.txt`） |
| HuggingFace 仓库 | `VAST-AI/UniRig` |
| HuggingFace revision | `36842e2b5947e9e60f89275b83208c8e74071c63`（模型卡标注 `license: mit`，拉取时无需 gate） |
| OPT 配置 | `facebook/opt-350m` @ `08ab08cc4b72ff5593870b5d527cf4230323703c`，仅 `config.json` |

### 权重清单（不随仓库分发）

| 文件 | 大小（bytes） | sha256 |
|---|---|---|
| `skeleton/articulation-xl_quantization_256/model.ckpt` | 1,439,617,174 | `d8cf9b42d56e7bc316d293597ecf8c4c39a8631cdd44a261ecf388242fabd0f4` |
| `skin/articulation-xl/model.ckpt` | 4,375,464,854 | `9d40cf42fb9d4c10d8b373d9f4f557c6fbbc5ebacae7ae6b3dce5a0d8a18bc33` |
| `facebook/opt-350m/config.json` | 644 | `3ec75df0e166476e342cf95226ba775d8155449a7b1e430728b3ca26b425e4ab` |

- `scripts/fetch_weights.py --check` 只校验本地缓存（完整 sha256），不下载；缺失时退出码 1。
- 下载时逐文件校验 size + sha256，通过后才原子移入缓存；失败/中断的半成品会清理，已完成的文件保留。
- 离线缓存布局与 `huggingface_hub` 一致：`<data_dir>/models/hf/hub/models--<org>--<repo>/blobs/<sha256>`、`snapshots/<revision>/<filename>`（列出的 blob 为 symlink/hardlink/copy）以及 `refs/main`（写入固定 revision）。
- 运行期子进程设置 `HF_HOME`、`HF_HUB_CACHE`、`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`，上游 `run.py` 以固定路径从缓存读取，不访问网络。
- `HF_ENDPOINT`（例如 `https://hf-mirror.com`）只影响 `fetch_weights.py` 的下载 URL；运行期始终离线。

## CUDA 依赖矩阵

Python **3.11**、Linux x86_64（cp311 wheels 已通过 PyPI / download.pytorch.org / data.pyg.org 的索引元数据核对可获取；尚未在真实 GPU 上安装验证）：

| 驱动支持的 CUDA（`nvidia-smi`） | 变体 | torch / torchvision | spconv | torch_scatter / torch_cluster | PyG find-links |
|---|---|---|---|---|---|
| ≥ 12.6（含 13.x） | `cu126` | `torch==2.7.1+cu126` / `torchvision==0.22.1+cu126` | `spconv-cu126==2.3.8` | `2.1.2+pt27cu126` / `1.6.3+pt27cu126` | `https://data.pyg.org/whl/torch-2.7.0+cu126.html` |
| 12.4 – 12.5 | `cu124` | `torch==2.6.0+cu124` / `torchvision==0.21.0+cu124` | `spconv-cu124==2.3.8` | `2.1.2+pt26cu124` / `1.6.3+pt26cu124` | `https://data.pyg.org/whl/torch-2.6.0+cu124.html` |
| 12.0 – 12.3 | `cu121` | `torch==2.5.1+cu121` / `torchvision==0.20.1+cu121` | `spconv-cu121==2.3.8` | `2.1.2+pt25cu121` / `1.6.3+pt25cu121` | `https://data.pyg.org/whl/torch-2.5.0+cu121.html` |
| 11.8 | `cu118` | `torch==2.5.1+cu118` / `torchvision==0.20.1+cu118` | `spconv-cu118==2.3.8` | `2.1.2+pt25cu118` / `1.6.3+pt25cu118` | `https://data.pyg.org/whl/torch-2.5.0+cu118.html` |
| < 11.8 | 不支持 | 跳过 UniRig 后端 | — | — | — |

- 公共 Python 依赖锁定在 `scripts/requirements/unirig-common.txt`（transformers、pytorch-lightning、timm、bpy 4.2.0、trimesh、open3d、pyrender 等）。
- 选择依据是**驱动支持的 CUDA 版本**（`nvidia-smi` 输出），不是 `nvcc` 版本；后向兼容的 CUDA 12.x/11.8 wheel 可在更高驱动上运行。
- 建议显存 ≥ 8 GB（官方 quick inference 的参考量级）；显存不足时 `rig_character` 返回 `PROCESS_FAILED` 并附显存不足提示与日志。

## flash-attn 兼容

- 上游 `unirig_skin.py` 无条件 `from flash_attn.modules.mha import MHA` 并用于 cross-attention；默认不要求安装 flash-attn。
- `backends/run_unirig.py` 在导入上游 `run.py` 前尝试真实 `flash_attn.modules.mha`，不可用时注册内置 `backends/_flash_attn_compat.py`：纯 PyTorch `MHA`，参数名/形状（`Wq`、`Wkv` 为 `[2*head_dim*num_heads_kv, embed_dim]`、`out_proj`）与 flash-attn 2.7 非 flash 路径一致，以兼容固定 checkpoint；会打印 `[unirigflow] flash_attn 不可用，使用内置 PyTorch MHA 兼容实现`。
- AR/OPT 模型配置使用 `_attn_implementation: sdpa`（PyTorch `scaled_dot_product_attention`），不依赖 flash-attn。
- 兼容实现与 runner 的单元测试需要 torch，轻量 Server venv 中会自动跳过；**GPU 上的数值/性能表现尚未实测**。

## 推理流程（绑定到固定 commit 的实际入口）

5 个阶段，工作目录为 UniRig 仓库，临时目录 `<repo>/.unirigflow/<run_id>/`（结束清理）：

1. `python -m src.data.extract`：输入模型 → npz。
2. `python backends/run_unirig.py`（骨架任务）：生成 `skeleton.fbx`。
3. `python -m src.data.extract`：骨架 FBX → npz。
4. `python backends/run_unirig.py`（蒙皮任务，`--data_name=raw_data.npz`）：生成 `skin.fbx`。
5. `python -m src.inference.merge`：合并蒙皮到原模型，输出临时 GLB，之后由 `tools/rig.py` 原子替换到 `workspace/out/<name>_rigged.glb`。

每次运行使用生成的临时配置（`skeleton_task.yaml` / `skin_task.yaml` / `skin_transform.yaml` / `ar_model.yaml`），其中 `resume_from_checkpoint` 保留上游路径字符串（`experiments/.../model.ckpt`），由上游离线缓存解析。

蒙皮阶段的体素化后端可用 `UNIRIGFLOW_SKIN_BACKEND=pyrender|open3d` 选择，默认 `pyrender`（需要 EGL/OpenGL；无头环境可试 `open3d`）。

## 实测状态

**尚未在真实 NVIDIA GPU 上实测。** 当前开发机为 macOS（无 NVIDIA GPU），无法运行 `install.sh` 的 Linux 后端安装、`scripts/smoke.sh`、`@pytest.mark.gpu` 集成测试或真实推理。

> **一键验收**：在 Linux / WSL2 + NVIDIA 机器上运行 `./scripts/validate_gpu.sh`，会依次执行 doctor → 权重
> `--check` → GPU 集成测试 → `smoke.sh` → 生成 `workspace/gpu-validation.md`（含下面表格可直接粘贴的一行）。
> 完整步骤、预期结果与回填方式见 [gpu-validation.md](gpu-validation.md)。

已完成但非 GPU 实测的验证：

- 上游 pinned commit 的源码/配置（任务配置、transform、extract/merge/run 参数）已逐项核对，后端测试用假的子进程执行器覆盖了 5 阶段命令、离线环境变量、超时/取消/失败映射与临时文件清理。
- `install.sh` 与 `scripts/smoke.sh` 已通过 `bash -n` 语法检查；CUDA 变体的 cp311 wheel 可获取性已核对索引元数据；`scripts/fetch_weights.py --check` 已验证缺失时返回 1；示例 GLB 生成器可生成可被 `inspect_glb` 解析的未绑定模型。

在 Linux / WSL2 + NVIDIA GPU（显存 ≥ 8 GB、驱动支持 CUDA ≥ 11.8、Python 3.11 或 uv）上实测后，请填写下表：

| 日期 | 环境（GPU / 驱动 / CUDA / WSL2） | 变体 | torch / spconv / PyG | UniRig commit | `install.sh` | `smoke.sh` |
|---|---|---|---|---|---|---|
| 待实测 | Linux/WSL2 + NVIDIA | 待定 | 待定 | `6793c664` | 待实测 | 待实测 |

实测步骤（详细说明见 [gpu-validation.md](gpu-validation.md)）：

```bash
./install.sh --with-weights --yes
./scripts/validate_gpu.sh
# 等价于分步执行：
# .venv/bin/python -m unirigflow.doctor
# .venv/bin/python scripts/fetch_weights.py --check
# UNIRIGFLOW_RUN_GPU_TESTS=1 .venv/bin/python -m pytest tests/test_gpu_integration.py -m gpu -s
# ./scripts/smoke.sh
# .venv/bin/python scripts/collect_env.py --output workspace/gpu-validation.md
```

## 环境变量速查

| 变量 | 默认 | 说明 |
|---|---|---|
| `UNIRIGFLOW_WORKSPACE` | <repo>/workspace 或 ~/UniRigFlow/workspace | 路径白名单根 |
| `UNIRIGFLOW_DATA_DIR` | ~/.local/share/unirigflow | venv、UniRig 源码、权重、job、锁、日志 |
| `UNIRIGFLOW_BLENDER` | 自动探测 | Blender 可执行文件 |
| `UNIRIGFLOW_UNIRIG_PYTHON` | <data_dir>/unirig-venv/bin/python | UniRig 独立 venv |
| `UNIRIGFLOW_RIG_TIMEOUT` | 1800 | rig_character 总超时（秒），覆盖全部 5 个阶段 |
| `UNIRIGFLOW_POST_TIMEOUT` | 600 | postprocess_rig 超时（秒） |
| `UNIRIGFLOW_INSPECT_TIMEOUT` | 120 | inspect_rig 子进程超时（秒） |
| `UNIRIGFLOW_MAX_INPUT_MB` | 200 | 输入大小上限 |
| `UNIRIGFLOW_SKIN_BACKEND` | pyrender | 蒙皮体素化后端：`pyrender` 或 `open3d` |
| `HF_ENDPOINT` | https://huggingface.co | 仅 fetch_weights.py 的下载端点（如 https://hf-mirror.com） |
| `SMOKE_ALLOW_SKIP` | 0 | 设为 1 时 smoke.sh 在后端未就绪时只跑 doctor 并成功退出 |
| `UNIRIGFLOW_RUN_GPU_TESTS` | 未设置 | 设为 1 才运行 `@pytest.mark.gpu` 测试（默认跳过） |
