# Third-Party Notices

UniRigFlow 只包含本项目的编排代码（MIT，见 [LICENSE](LICENSE)）。以下组件**不随本仓库或发行包分发**，由使用者按各自许可自行获取和使用。

## 非官方声明

UniRigFlow 是第三方编排层，与 VAST-AI（UniRig / VAST-AI-Research）、Blender Foundation、DeepSeek 均无关联，也未获其背书。使用本项目产生的任何模型、资产及商用风险由使用者自行评估。

## 组件

| 组件 | 许可 | 与本项目的关系 | 使用者需要做什么 |
|---|---|---|---|
| [UniRig](https://github.com/VAST-AI-Research/UniRig) | MIT | 安装脚本（`install.sh`）克隆到 `<data_dir>/unirig/UniRig` 并 checkout 固定 commit；仅在子进程中运行其推理入口。源码不随本仓库分发 | 保留其版权与许可声明，遵守 MIT |
| [Blender](https://www.blender.org/) | GPL-2.1-or-later | **不打包、不链接**，仅通过 `blender --background --python` 子进程调用 | 自行安装 Blender 4.2+；如再分发 Blender 二进制须遵守 GPL |
| UniRig 模型权重（HuggingFace `VAST-AI/UniRig`） | 据模型卡标注为 `mit`（请以模型卡为准） | **不随仓库或 PyPI 包分发**，由 `scripts/fetch_weights.py` 按固定 revision 拉取并校验 sha256，缓存到 `<data_dir>/models/hf` | 自行阅读模型卡确认许可与商用条件，不得把权重提交进本仓库 |
| OPT 文本模型（HuggingFace `facebook/opt-350m`） | 见模型卡 | 不属于本仓库；UniRig 推理时由同一权重拉取脚本按固定 revision 缓存到本地 | 自行阅读模型卡确认许可与商用条件 |
| [fastmcp](https://github.com/jlowin/fastmcp)、[pydantic](https://docs.pydantic.dev/) | 见各自仓库（MIT / MIT） | PyPI 依赖，安装时由 pip/uv 获取，不随本仓库分发 | 遵守各自许可 |
| PyTorch、torchvision、spconv、cumm、torch_scatter、torch_cluster、flash-attn 等 | 各自许可 | 仅由 `install.sh` 安装到独立 UniRig venv，不随本仓库分发；flash-attn 默认不装 | 遵守各自许可 |
| Blender 后处理脚本 `fix_rig.py` | 本项目 MIT | 随本仓库/PyPI 包分发，在 Blender 子进程内运行 | 受本项目 MIT 许可约束 |

## 固定版本（运行时与安装脚本使用的上游引用）

| 上游 | 固定引用 |
|---|---|
| UniRig 仓库 | commit `6793c6640ff01c8fb389f3993434124bb43d2933`（`https://github.com/VAST-AI-Research/UniRig`） |
| UniRig 权重 | HuggingFace `VAST-AI/UniRig` revision `36842e2b5947e9e60f89275b83208c8e74071c63` |
| OPT 文本模型 | HuggingFace `facebook/opt-350m` revision `08ab08cc4b72ff5593870b5d527cf4230323703c` |

这些常量定义在 `src/unirigflow/weights.py`，修改前请同步更新本文档与 `README.md`。

## 不分发声明

本仓库与发行包（wheel / sdist / GitHub Release 附件）**不包含**：

- UniRig 源码或其模型权重、OPT 权重；
- Blender 二进制或 Blender 的 GPL 代码；
- 任何虚拟环境（`.venv`、`unirig-venv`）或 PyTorch / CUDA 依赖 wheel。

使用者获取、使用上述第三方组件产生的一切合规与许可责任由使用者自行承担。
