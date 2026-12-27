# macOS 仅后处理（postprocess-only）

macOS（包括 Apple Silicon）不提供 NVIDIA CUDA，因此 `rig_character` 会返回 `GPU_UNAVAILABLE`。
但以下功能可用且不需要 GPU：

- `postprocess_rig`：调用本机 Blender 4.2+ 执行 `fix_rig.py`（单一 root 骨、骨骼改名、权重清理/归一、
  影响数上限、导出 Godot 可用 GLB 与 JSON 报告）
- `inspect_rig`：纯 Python 解析 GLB（骨骼数、root 骨、权重影响、未加权顶点、问题列表）
- job 模式、MCP progress、日志/job 轮转

适合：在 Linux/WSL2 + NVIDIA 机器上绑定好模型后，把 `*_rigged.glb` 拿到 Mac 上做后处理与检查；或已有
其他工具产出的绑定模型，仅用 UniRigFlow 做规范化导出。

## 方式 A：不克隆仓库（PyPI / uvx + 本机 Blender）

1. 安装 Blender 4.2+（任选其一）：
   - `brew install --cask blender`
   - 或从 <https://www.blender.org/download/> 下载并拖进「应用程序」。
   默认探测路径包含 `/Applications/Blender.app/Contents/MacOS/Blender`；装在别处时设置
   `UNIRIGFLOW_BLENDER=/path/to/Blender`。
2. 确认可执行：
   ```bash
   "/Applications/Blender.app/Contents/MacOS/Blender" --version
   ```
3. 按 [clients.md](clients.md) 的 uvx 配置（[config/uvx_config.json.example](../config/uvx_config.json.example)）
   挂载到客户端，例如：
   ```json
   {
     "mcpServers": {
       "unirigflow": {
         "command": "uvx",
         "args": ["--from", "unirigflow", "unirigflow-mcp"],
         "env": {
           "UNIRIGFLOW_WORKSPACE": "/Users/<you>/UniRigFlow/workspace"
         }
       }
     }
   }
   ```
   uvx / pip 安装时默认 workspace 是 `~/UniRigFlow/workspace`（可用 `UNIRIGFLOW_WORKSPACE` 覆盖），
   数据目录是 `~/.local/share/unirigflow`。
4. 把需要处理的模型放进 workspace，然后调用：
   - `inspect_rig("model.glb")`
   - `postprocess_rig("model.glb")` → 输出 `workspace/out/model_godot.glb` 与报告

> `uvx` 只提供轻量 Server；它不下载权重、不安装 UniRig 后端。需要 `rig_character` 时仍须在
> Linux/WSL2 + NVIDIA 上按 README 用仓库安装后端。

## 方式 B：克隆仓库（本地 venv）

```bash
git clone git@github.com:huangsongyuan/UnirigFlow.git
cd UnirigFlow
./install.sh                     # macOS 只建轻量 .venv，跳过 UniRig 后端
.venv/bin/unirigflow-doctor      # 应显示 postprocess_rig=yes（已装 Blender）、rig_character=no
.venv/bin/python scripts/make_sample.py   # 可选：生成 workspace/sample.glb
.venv/bin/unirigflow-mcp         # 启动 stdio Server
```

客户端配置使用 `config/claude_desktop_config.json.example`（`command` 指向 `<REPO>/.venv/bin/python`），
把 `<REPO>` 替换为仓库绝对路径。

## 端到端示例（Claude Desktop 等客户端）

1. 准备一个已绑定或未绑定的 GLB，放到 workspace 根（例如 `character.glb`）。
2. 让 Agent 依次调用：
   - `inspect_rig("character.glb")`：查看骨骼、root 骨、权重问题；
   - `postprocess_rig("character.glb")`：得到 `out/character_godot.glb` 与 `out/character_godot.report.json`；
   - `inspect_rig("out/character_godot.glb")`：确认问题已修复。
3. 把 `workspace/out/character_godot.glb` 导入 Godot。

## 开发与测试

```bash
.venv/bin/ruff check .
.venv/bin/python -m pytest            # 无 GPU 用例；有 Blender 时自动跑 @pytest.mark.blender 用例
```

## 常见问题

| 现象 | 处理 |
|---|---|
| `doctor` 的 `blender` 行显示「未找到」 | 设置 `UNIRIGFLOW_BLENDER` 为 Blender 可执行文件绝对路径 |
| `postprocess_rig` 返回 `BACKEND_MISSING` | 同上；确认 Blender ≥ 4.2 且可执行 `--version` |
| `rig_character` 返回 `GPU_UNAVAILABLE` | macOS 预期行为；到 Linux/WSL2 + NVIDIA 机器运行绑定 |
| 工具报 `PATH_DENIED` | 输入/输出路径必须在 `UNIRIGFLOW_WORKSPACE` 内，且不要用 symlink 逃逸 |
