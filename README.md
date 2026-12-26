# UniRigFlow

> **非官方声明**：UniRigFlow 是第三方编排层，与 VAST-AI（UniRig）、Blender Foundation、DeepSeek 均无关联，也未获其背书。模型权重的商用许可请自行阅读模型卡评估；使用本项目产生的一切风险由使用者自行承担。

把 **UniRig 自动绑定** 和 **Blender 绑定后处理** 串成一条 stdio MCP 流水线：任何支持 MCP 的客户端（Claude Desktop、Happen、DeepSeek Harness 等）挂载后，都能让 Agent 调用 `rig_character` → `postprocess_rig` → 得到 Godot 可用的 GLB。

## 当前状态：M0 骨架（已完成）

- ✅ 轻量 MCP Server（fastmcp，stdio），工具：`rig_character` / `postprocess_rig` / `inspect_rig` / `get_job` / `list_jobs` / `cancel_job`；已用真实 stdio 子进程验证握手与调用
- ✅ workspace 路径白名单（含 symlink 逃逸防护）、输出名清理、子进程封装（无 shell、最小 env、超时、取消、进程组强杀、日志截断）
- ✅ job 记录与单 worker 队列 + 跨进程文件锁（`rig_character(job=true)` → `get_job` / `cancel_job`）
- ✅ Blender 后处理脚本 `src/unirigflow/blender_scripts/fix_rig.py`（导入、单一 root 骨、骨骼改名并同步顶点组、权重归一/阈值/影响数上限/空组清理、导出 GLB、报告 JSON）——在 macOS + Blender 5.2.2 上实测通过
- ✅ `inspect_rig`：纯 Python 解析 GLB（无需 Blender），给出骨骼数、root 骨、最大权重影响数、未加权顶点、越界关节引用
- ⏳ M1：UniRig 推理后端（独立 venv + CUDA 依赖矩阵）、`scripts/fetch_weights.py`、端到端冒烟。当前 `rig_character` 校验输入后返回 `BACKEND_MISSING`
- macOS：Server 与 Blender 后处理可用；`rig_character` 需要 NVIDIA CUDA（Linux / WSL2）

规划见 [PLAN.md](PLAN.md)，安装决策见 [docs/install-matrix.md](docs/install-matrix.md)。

## 工具

| 工具 | 作用 | 状态 |
|---|---|---|
| `rig_character(model_path, output_name?, seed?, job?)` | 调用 UniRig 推理，输出 `workspace/out/<name>_rigged.glb` | M1（M0 返回 `BACKEND_MISSING`） |
| `postprocess_rig(rigged_path, output_name?, options?)` | `blender --background --python fix_rig.py`，输出 `workspace/out/<name>_godot.glb` + 报告 | 可用（需本机 Blender） |
| `inspect_rig(glb_path)` | 只读检查：骨骼数、root 骨、最大权重影响、未加权顶点、问题列表 | 可用 |
| `get_job(job_id)` / `cancel_job(job_id)` | 长任务状态 / 取消 | 可用 |

所有路径都必须在 `UNIRIGFLOW_WORKSPACE`（默认 `<repo>/workspace`）内，且输入扩展名限定为 `.glb/.gltf/.obj/.fbx`。

## 快速开始（开发 / macOS 仅后处理）

```bash
./install.sh                 # 检测环境 + 建轻量 Server venv（M1 前不装 UniRig 后端）
.venv/bin/unirigflow-doctor  # 环境体检
.venv/bin/unirigflow-mcp     # 启动 stdio MCP Server
.venv/bin/python -m pytest   # 测试（Blender 不可用时会自动跳过 blender 集成测试）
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
- 用 `uvx --from . unirigflow-mcp` 或安装后的 `unirigflow-mcp` 命令同样可用。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `UNIRIGFLOW_WORKSPACE` | 仓库内 `workspace/`，否则 `~/UniRigFlow/workspace` | 路径白名单根目录 |
| `UNIRIGFLOW_DATA_DIR` | `~/.local/share/unirigflow` | venv、权重、日志、job 状态 |
| `UNIRIGFLOW_BLENDER` | 自动探测 | Blender 可执行文件路径 |
| `UNIRIGFLOW_UNIRIG_PYTHON` | `<DATA_DIR>/unirig-venv/bin/python` | UniRig 独立 venv 的解释器 |
| `UNIRIGFLOW_RIG_TIMEOUT` | `1800` | rig_character 超时（秒） |
| `UNIRIGFLOW_POST_TIMEOUT` | `600` | postprocess_rig 超时（秒） |
| `UNIRIGFLOW_MAX_INPUT_MB` | `200` | 输入文件大小上限 |

## 硬件与许可

- `rig_character` 需要 NVIDIA CUDA GPU（Linux / WSL2）；Windows 原生与 Apple Silicon 不提供绑定推理。
- 本仓库代码 MIT；UniRig（MIT）、Blender（GPL，仅子进程调用，不打包）、模型权重（不随仓库分发，按固定 revision 拉取）见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
