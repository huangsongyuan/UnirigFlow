# 客户端接入

UniRigFlow 是本地 stdio MCP Server，不监听端口。任何支持 stdio MCP 的客户端都用同一组
`command` / `args` / `env`。下面给出几种挂载方式，按你是否需要完整 `rig_character` 流水线选择。

| 方式 | 启动命令 | 适合场景 | 仓库文件 |
|---|---|---|---|
| 本地 checkout 的 venv | `<REPO>/.venv/bin/python -m unirigflow.server` | 完整流水线（`./install.sh` 已装后端/权重） | `config/claude_desktop_config.json.example`、`config/dsh_patch.yml` |
| PyPI / uvx（轻量 Server） | `uvx --from unirigflow unirigflow-mcp` | 只用 `inspect_rig` / `postprocess_rig`，或已单独装好后端 | `config/uvx_config.json.example` |
| WSL2（Windows 客户端） | `wsl.exe -d <Distro> -- <WSL_PATH>/.venv/bin/python -m unirigflow.server` | 完整流水线（NVIDIA GPU） | `docs/wsl.md` |
| macOS 仅后处理 | 本地 venv 或 uvx + 已安装 Blender 4.2+ | `postprocess_rig` / `inspect_rig` | `docs/macos-postprocess.md` |

> **重要**：PyPI 包 / `uvx` 只包含轻量 MCP Server（fastmcp/pydantic）。UniRig 独立 venv、固定 commit
> 源码、模型权重与 Blender **不会随包分发**；完整 `rig_character` 仍需在 Linux/WSL2 + NVIDIA 上运行仓库的
> `./install.sh --with-weights --yes`（权重拉取脚本 `scripts/fetch_weights.py` 也只在仓库里，不在 wheel 中）。
> 轻量 Server 只要 `UNIRIGFLOW_DATA_DIR` 指向已安装的后端目录（默认 `~/.local/share/unirigflow`）即可复用该后端。

## 通用配置模板

把占位符换成实际绝对路径：

```json
{
  "mcpServers": {
    "unirigflow": {
      "command": "uvx",
      "args": ["--from", "unirigflow", "unirigflow-mcp"],
      "env": {
        "UNIRIGFLOW_WORKSPACE": "/absolute/path/to/workspace",
        "UNIRIGFLOW_RIG_TIMEOUT": "1800"
      }
    }
  }
}
```

- `uvx` 首次启动会解析并缓存 `unirigflow` 及其依赖；需要固定版本时写
  `"args": ["--from", "unirigflow==0.1.0", "unirigflow-mcp"]`。
- 不想依赖 PyPI 时，用仓库 venv：`command` 指向 `<REPO>/.venv/bin/python`（Windows 为
  `<REPO>\.venv\Scripts\python.exe`），`args` 为 `["-m", "unirigflow.server"]`。
- `UNIRIGFLOW_WORKSPACE` 建议显式设置：非 checkout 安装（uvx / pip）默认落到
  `~/UniRigFlow/workspace`；所有输入/输出路径必须在该目录内。
- 把输入模型放进 `UNIRIGFLOW_WORKSPACE`（或 `workspace/`），工具输出在 `workspace/out/`。

## 环境变量（客户端常用）

| 变量 | 默认 | 说明 |
|---|---|---|
| `UNIRIGFLOW_WORKSPACE` | checkout: `<repo>/workspace`；否则 `~/UniRigFlow/workspace` | 路径白名单根目录 |
| `UNIRIGFLOW_DATA_DIR` | `~/.local/share/unirigflow`（Windows `%LOCALAPPDATA%\unirigflow`） | UniRig venv、源码、权重、日志、job 状态、锁 |
| `UNIRIGFLOW_BLENDER` | 自动探测（含 macOS `/Applications/Blender.app/Contents/MacOS/Blender`） | Blender 4.2+ 可执行文件 |
| `UNIRIGFLOW_RIG_TIMEOUT` | `1800` | `rig_character` 总超时（秒） |
| `UNIRIGFLOW_POST_TIMEOUT` | `600` | `postprocess_rig` 超时（秒） |

完整环境变量见 [README.md](../README.md#环境变量)。

## 客户端示例

### Claude Desktop

把 [claude_desktop_config.json.example](../config/claude_desktop_config.json.example) 合并进：

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`（WSL 场景见 [wsl.md](wsl.md)）
- Linux: `~/.config/Claude/claude_desktop_config.json`

改完重启 Claude Desktop；在工具列表里应能看到 `rig_character` / `postprocess_rig` / `inspect_rig` /
`get_job` / `list_jobs` / `cancel_job`。

### DeepSeek Harness（DSH）

参考 [dsh_patch.yml](../config/dsh_patch.yml)。不同 DSH 版本的字段名可能不同，按你所用版本的 profile
文档调整，保持 `command` / `args` / `env` 的值与示例一致即可。

### 通用 stdio 客户端

任何客户端只要能配置 `command` + `args` + `env` 即可：使用上面的通用配置模板，或直接运行
`<REPO>/.venv/bin/unirigflow-mcp` / `uvx --from unirigflow unirigflow-mcp`。

## 快速验证

1. `unirigflow-doctor`（或 `uvx --from unirigflow unirigflow-doctor`）查看 `tools` 一行：
   - macOS / 无 GPU：`inspect_rig=yes, postprocess_rig=yes(需 Blender), rig_character=no`
   - Linux/WSL2 + GPU 且后端/权重就绪：`rig_character=yes`
2. 在客户端里调用 `list_jobs`，应返回 `{"ok": true, "jobs": []}`。
3. 先 `inspect_rig` 看模型；`postprocess_rig` 需要 Blender；`rig_character` 需要完整后端。

`tests/test_client_configs.py` 会用示例配置中的 `command/args/env` 启动真实 stdio 子进程并调用工具；
`config/uvx_config.json.example` 和 `plugin/manifest.json` 的结构也由测试校验。

## 关于插件 manifest

`plugin/manifest.json` 只是一个可选的**信息性薄清单**：列出名称、仓库地址、安装文档和默认 stdio 配置，
不包含任何代码、二进制、权重或客户端专属逻辑。本项目不是 Blender 插件，也不是某客户端的专属插件；
各客户端始终以 MCP Server 方式独立挂载。
