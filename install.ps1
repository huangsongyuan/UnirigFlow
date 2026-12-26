# UniRigFlow installer for Windows.
# Native Windows has no supported CUDA backend: this script checks for WSL2 and
# tells you how to run install.sh inside it.
$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
Write-Host "==> UniRigFlow (Windows)"
Write-Host "原生 Windows 不提供 UniRig 推理后端（需要 NVIDIA CUDA + Linux 依赖栈）。"

$wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
if (-not $wsl) {
    Write-Host ""
    Write-Host "未检测到 WSL。请以管理员身份运行:"
    Write-Host "  wsl --install -d Ubuntu"
    Write-Host "重启后进入 Ubuntu，安装 NVIDIA 驱动（Windows 侧驱动即可透传），然后执行:"
    Write-Host "  cd /mnt/c/.../UnirigFlow && ./install.sh"
    exit 1
}

Write-Host "已检测到 WSL。在 WSL 中执行:"
Write-Host "  cd \$(wslpath '$repo') && ./install.sh"
Write-Host ""
Write-Host "仅做 Blender 后处理（inspect_rig / postprocess_rig）可原生运行:"
Write-Host "  py -3 -m venv .venv; .venv\Scripts\pip install -e .; .venv\Scripts\unirigflow-mcp"
exit 0
