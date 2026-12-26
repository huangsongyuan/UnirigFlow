# Third-Party Notices

UniRigFlow 只包含本项目的编排代码（MIT）。以下组件**不随本仓库分发**，由使用者按各自许可自行获取和使用。

| 组件 | 许可 | 与本项目的关系 | 使用者需要做什么 |
|---|---|---|---|
| [UniRig](https://github.com/VAST-AI-Research/UniRig) | MIT | 安装脚本克隆到缓存目录（固定 commit），子进程调用 | 保留其版权声明，遵守 MIT |
| [Blender](https://www.blender.org/) | GPL-2.1-or-later | **不打包、不链接**，仅通过 `blender --background --python` 子进程调用 | 自行安装 Blender；如再分发 Blender 二进制须遵守 GPL |
| UniRig 模型权重（HuggingFace） | 见模型卡 | **不随仓库分发**，由 `scripts/fetch_weights.py` 按固定 revision 拉取 | 自行阅读模型卡，确认商用许可与合规 |
| spconv / torch_scatter / flash-attn / PyTorch 等 Python 依赖 | 各自许可 | 由 install 脚本安装到独立 venv，不随仓库分发 | 遵守各自许可 |

## 非官方声明

UniRigFlow 是第三方编排层，与 VAST-AI（UniRig）、Blender Foundation、DeepSeek 均无关联，也未获其背书。使用本项目产生的任何模型、资产及商用风险由使用者自行评估。
