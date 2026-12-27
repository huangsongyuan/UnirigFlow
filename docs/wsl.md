# WSL2 + NVIDIA GPU 指南

UniRig 推理后端只支持 Linux + NVIDIA CUDA。Windows 原生环境（即使有 NVIDIA 显卡）不提供
`rig_character`，所以完整流水线需要跑在 WSL2 里；Windows 侧的 Blender / Godot 可以继续用来
查看结果，但 `postprocess_rig` 所需的 Blender 建议也装在 WSL 内（见第 4 步）。

> 实测状态：本指南的 Server / doctor / stdio 客户端接入路径已用真实 stdio 子进程和本机
> Blender 验证；WSL2 + NVIDIA 上的 `install.sh` 与真实推理步骤尚未在 WSL 实机上复核
> （与 [install-matrix.md](install-matrix.md) 的「实测状态」一致）。遇到差异请以 doctor 输出为准。

## 1. 前置条件

| 项目 | 要求 |
|---|---|
| Windows | Windows 10 22H2+ 或 Windows 11 |
| WSL | WSL2 + Ubuntu 22.04 / 24.04（`wsl --status` 应显示版本 2） |
| NVIDIA 驱动 | Windows 侧安装较新的 Game Ready / Studio 驱动（含 WSL CUDA 支持，建议 ≥ 535）；**WSL 内不要另装驱动** |
| 显存 | ≥ 8 GB |
| 磁盘 | 约 15 GB 可用（权重约 5.5 GiB + UniRig venv / torch / 缓存） |
| 其他 | Blender 4.2+（Linux 版，供后处理）、`git`、`python3` / `uv` |

## 2. 安装 WSL2 与验证 GPU

在 **Windows PowerShell（管理员）** 中：

```powershell
wsl --install -d Ubuntu-22.04
wsl --update
```

重启后进入 Ubuntu，确认 WSL 内能看到显卡：

```bash
nvidia-smi
```

能看到 GPU 型号与驱动版本即可。若 `nvidia-smi` 不存在，先在 Windows 侧更新 NVIDIA 驱动并执行
`wsl --shutdown` 后重开终端。

## 3. 在 WSL 内安装 UniRigFlow

代码与运行数据请放在 **WSL 的 Linux 文件系统**（例如 `~/projects/UnirigFlow`），不要放在
`/mnt/c/...`：跨文件系统 IO 很慢，且权限 / 符号链接行为不一致。

```bash
sudo apt-get update
sudo apt-get install -y git python3 python3-venv curl

mkdir -p ~/projects && cd ~/projects
git clone git@github.com:huangsongyuan/UnirigFlow.git
cd UnirigFlow

./install.sh --with-weights --yes
.venv/bin/unirigflow-doctor
```

- 网络慢或 HuggingFace 不可达时：`HF_ENDPOINT=https://hf-mirror.com ./install.sh --with-weights --yes`。
- `install.sh` 会按驱动/CUDA 版本在 UniRig 独立 venv 里安装 torch / spconv / PyG，把固定 commit 的
  UniRig 源码 checkout 到 `~/.local/share/unirigflow/unirig/UniRig`，并下载固定 revision 的权重到
  `~/.local/share/unirigflow/models`。
- 安装脚本可重复执行：只修复缺失部分；`--with-flash-attn` 默认不装（需要 nvcc，失败不致命）。
- 装完重新跑一次 doctor，确认 `gpu` 有显卡型号、`unirig : ready`、`weights : present`、
  `rig_character=yes`。

## 4. 安装 Blender（Linux 版，供 postprocess_rig）

```bash
mkdir -p ~/opt && cd ~/opt
curl -LO https://download.blender.org/release/Blender4.2/blender-4.2.3-linux-x64.tar.xz
tar -xf blender-4.2.3-linux-x64.tar.xz
```

WSL 默认不启动 systemd 服务，`snap` 往往不可用，推荐用上面的官方压缩包。设置路径后写进 shell
配置（`~/.bashrc`）：

```bash
export UNIRIGFLOW_BLENDER=$HOME/opt/blender-4.2.3-linux-x64/blender
```

然后 `.venv/bin/unirigflow-doctor` 的 `blender` 行应显示版本号，`postprocess_rig=yes`。
（也可以在 WSL 内用 `apt` 安装 Blender，但 Ubuntu 仓库版本可能低于 4.2，不满足要求。）

## 5. 冒烟与测试

```bash
./scripts/smoke.sh
UNIRIGFLOW_RUN_GPU_TESTS=1 .venv/bin/python -m pytest tests/test_gpu_integration.py -m gpu -s
```

第一次推理会加载权重到显存，耗时可能从几十秒到几分钟；同步调用时会收到 MCP progress 通知，
或使用 `rig_character(..., job=true)` 后轮询 `get_job`。

## 6. Windows 客户端接入 WSL 里的 Server

Claude Desktop（Windows 版）等客户端可以直接用 `wsl.exe` 作为 stdio 命令启动 WSL 内的 Server
（把 <WSL_USER>、Ubuntu-22.04、仓库路径换成实际值）：

```json
{
  "mcpServers": {
    "unirigflow": {
      "command": "wsl.exe",
      "args": [
        "-d", "Ubuntu-22.04",
        "--",
        "/home/<WSL_USER>/projects/UnirigFlow/.venv/bin/python",
        "-m", "unirigflow.server"
      ]
    }
  }
}
```

- 默认 workspace 会落到 WSL 内仓库的 `workspace/`，数据目录在 WSL 的
  `~/.local/share/unirigflow`；如要改，需通过 `WSLENV` 才能把 Windows 侧的环境变量传进 WSL，例如：
  ```json
  "env": {
    "WSLENV": "UNIRIGFLOW_WORKSPACE/p:UNIRIGFLOW_RIG_TIMEOUT/u",
    "UNIRIGFLOW_WORKSPACE": "/home/<WSL_USER>/projects/UnirigFlow/workspace",
    "UNIRIGFLOW_RIG_TIMEOUT": "1800"
  }
  ```
- Windows 侧的 Blender 不会被 WSL 里的 Linux 路径直接用到；后处理在 WSL 内完成（第 4 步）。
- 这份 `wsl.exe` 片段尚未在 Windows + Claude Desktop 实机验证；它与
  `config/claude_desktop_config.json.example` 使用相同的 `python -m unirigflow.server` 入口，
  该入口已用真实 stdio 子进程测试过。

## 7. 常见问题

| 现象 | 处理 |
|---|---|
| WSL 内 `nvidia-smi` 不存在 | 更新 Windows NVIDIA 驱动，`wsl --shutdown` 后重开 |
| doctor 显示 `GPU_UNAVAILABLE` | 确认在 WSL 内执行（不是 Windows 原生 PowerShell）、`nvidia-smi` 正常 |
| 推理时 CUDA out of memory | 关闭其他占用显存的程序；显存需 ≥ 8 GB；同一时刻只有一个推理任务（`heavy.lock` 会串行化） |
| `flash_attn` 相关警告 | 默认使用内置兼容实现，可忽略；需要时 `./install.sh --with-flash-attn` |
| 蒙皮阶段 OpenGL/EGL 报错 | 设置 `UNIRIGFLOW_SKIN_BACKEND=open3d` 后重试 |
| 拉取权重失败 | 使用 `HF_ENDPOINT=https://hf-mirror.com` 重跑 `scripts/fetch_weights.py --yes` |
| 端口/超时 | Server 是 stdio，不监听端口；超时由 `UNIRIGFLOW_RIG_TIMEOUT` / `UNIRIGFLOW_POST_TIMEOUT` 控制 |
| 日志/任务堆积 | 自动轮转，默认保留最近 50 个 rig 日志与 200 条 job（14 天）；可用 `UNIRIGFLOW_LOG_MAX_FILES` 等调整 |
