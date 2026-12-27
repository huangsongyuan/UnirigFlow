# UniRigFlow installer helper for Windows.
# Native Windows does not provide the UniRig CUDA backend. This script detects
# WSL2, converts the repository path with wslpath and prints (or runs with -Run)
# install.sh inside the selected WSL distribution.
#
# Examples:
#   .\install.ps1 -Run
#   .\install.ps1 -Distro Ubuntu-22.04 -Run -NoWeights
#   .\install.ps1 -InstallWsl
[CmdletBinding()]
param(
    [string]$Distro = "",
    [switch]$InstallWsl,
    [switch]$Run,
    [switch]$NoWeights
)

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
if (-not $repo) {
    $repo = Split-Path -Parent $MyInvocation.MyCommand.Path
}

function Write-Step {
    param([string]$Message)
    Write-Host "==> $Message"
}

function Quote-BashSingle {
    param([string]$Value)
    return "'" + ($Value -replace "'", "'\''") + "'"
}

Write-Step "UniRigFlow (Windows -> WSL2)"
Write-Host "原生 Windows 不提供 UniRig 推理后端（需要 NVIDIA CUDA + Linux 依赖栈）。"
Write-Host "完整流水线请在 WSL2 中运行 install.sh；详见 docs/wsl.md。"

$wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
$defaultDistro = "Ubuntu-22.04"
if ($Distro) { $defaultDistro = $Distro }

if (-not $wsl) {
    if ($InstallWsl) {
        Write-Step "未检测到 wsl.exe，执行: wsl.exe --install -d $defaultDistro"
        & wsl.exe --install -d $defaultDistro
        $code = $LASTEXITCODE
        Write-Host ""
        Write-Host "安装命令退出码: $code"
        Write-Host "请重启 Windows，首次启动 $defaultDistro 创建用户，然后在 WSL 内执行一次 sudo apt-get update。"
        Write-Host "之后重新运行: .\install.ps1 -Distro $defaultDistro -Run"
        exit $code
    }
    Write-Host ""
    Write-Host "未检测到 WSL。请以管理员身份打开 PowerShell 并执行:"
    Write-Host "  wsl --install -d Ubuntu-22.04"
    Write-Host "或直接重新运行: .\install.ps1 -InstallWsl"
    Write-Host "重启后进入 Ubuntu，确认 nvidia-smi 可用，再运行 .\install.ps1 -Run。"
    exit 1
}

function Get-WslDistros {
    $result = @()
    try {
        $raw = & wsl.exe -l -q 2>$null
        foreach ($line in @($raw)) {
            if ($null -eq $line) { continue }
            $clean = ($line -replace "`0", "").Trim()
            if ($clean) { $result += $clean }
        }
    } catch {
        return @()
    }
    return $result
}

$distros = @(Get-WslDistros)
if ($distros.Count -eq 0) {
    Write-Host ""
    Write-Host "wsl.exe 存在，但没有已安装的 WSL 发行版。"
    if ($InstallWsl) {
        Write-Step "执行: wsl.exe --install -d $defaultDistro"
        & wsl.exe --install -d $defaultDistro
        $code = $LASTEXITCODE
        Write-Host "安装命令退出码: $code。重启 Windows 并首次进入发行版后，重新运行 .\install.ps1 -Run。"
        exit $code
    }
    Write-Host "请执行:"
    Write-Host "  wsl --install -d $defaultDistro"
    Write-Host "或重新运行: .\install.ps1 -InstallWsl"
    exit 1
}

$targetDistro = ""
if ($Distro) {
    if ($distros -notcontains $Distro) {
        Write-Host "警告: 未在 wsl -l -q 中找到发行版 '$Distro'；已安装: $($distros -join ', ')"
    }
    $targetDistro = $Distro
} else {
    $ubuntu = @($distros | Where-Object { $_ -like "Ubuntu*" })
    if ($ubuntu.Count -gt 0) {
        $targetDistro = $ubuntu[0]
    } else {
        $targetDistro = $distros[0]
    }
}

$repoWin = (Resolve-Path -LiteralPath $repo).Path
$wslRepo = ""

# A path opened through \\wsl$\<distro>\... or \\wsl.localhost\<distro>\... already lives in WSL.
if ($repoWin -match '^\\\\wsl(?:\.localhost)?\\[^\\]+\\(.*)$') {
    $wslRepo = "/" + ($Matches[1] -replace '\\', '/')
} else {
    try {
        $rawPath = & wsl.exe -d $targetDistro -- wslpath -a -u "$repoWin" 2>$null
        if ($null -ne $rawPath) {
            $wslRepo = (($rawPath | Select-Object -First 1) -replace "`0", "").Trim()
        }
    } catch {
        $wslRepo = ""
    }
}

if (-not $wslRepo) {
    Write-Host ""
    Write-Host "无法把仓库路径转换为 WSL 路径: $repoWin"
    Write-Host "请确认发行版 '$targetDistro' 可启动（wsl.exe -d $targetDistro -- true），"
    Write-Host "或把仓库克隆到 WSL 内（例如 ~/projects/UnirigFlow）后在那里运行 ./install.sh。"
    exit 1
}

if ($wslRepo.StartsWith("/mnt/")) {
    Write-Host ""
    Write-Host "提示: 仓库位于 Windows 文件系统（$wslRepo）。跨文件系统 IO 较慢且权限/符号链接行为不同，"
    Write-Host "建议在 WSL 内执行: mkdir -p ~/projects && git clone <repo> ~/projects/UnirigFlow 后重新安装。"
}

$quotedRepo = Quote-BashSingle $wslRepo
$installCmd = "cd $quotedRepo && bash ./install.sh"
if (-not $NoWeights) {
    $installCmd = "$installCmd --with-weights --yes"
}

Write-Step "已选择 WSL 发行版: $targetDistro"
Write-Host "仓库在 WSL 中的路径: $wslRepo"
Write-Host ""
Write-Host "下一步:"
Write-Host "  1. 在 WSL 内运行安装脚本:"
Write-Host ('       wsl.exe -d {0} -- bash -lc "{1}"' -f $targetDistro, $installCmd)
Write-Host "  2. 在 WSL 内安装 Linux 版 Blender 4.2+（postprocess_rig 需要）并设置 UNIRIGFLOW_BLENDER，见 docs/wsl.md。"
Write-Host "  3. 环境体检: wsl.exe -d $targetDistro -- $wslRepo/.venv/bin/unirigflow-doctor"
Write-Host "  4. MCP 客户端使用 wsl.exe 启动 Server，配置片段见 docs/wsl.md。"
Write-Host ""
Write-Host "说明: 默认传入 --with-weights --yes（约 5.5 GiB，不进仓库）；只要轻量 Server 可加 -NoWeights。"

if (-not $Run) {
    Write-Host "加 -Run 可直接在 WSL 中执行上述安装命令。"
    exit 0
}

Write-Step "在 $targetDistro 中运行 install.sh ..."
& wsl.exe -d $targetDistro -- bash -lc $installCmd
$code = $LASTEXITCODE
if ($code -ne 0) {
    Write-Host "install.sh 退出码 $code；修复问题后可按 docs/wsl.md 重跑。"
    exit $code
}
Write-Step "完成。启动 MCP Server:"
Write-Host "  wsl.exe -d $targetDistro -- $wslRepo/.venv/bin/unirigflow-mcp"
exit 0
