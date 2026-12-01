[CmdletBinding()]
param(
    [string]$DataDirectory,
    [string]$ProgramsDirectory = [Environment]::GetFolderPath('Programs'),
    [string]$StartupDirectory = [Environment]::GetFolderPath('Startup'),
    [switch]$EnableStartupHotkeys,
    [switch]$NoStart,
    [switch]$RemoveShortcuts
)
$ErrorActionPreference = 'Stop'
$venv = Join-Path $PSScriptRoot '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$main = Join-Path $PSScriptRoot 'main.py'
$helper = Join-Path $PSScriptRoot 'launcher_hotkey.py'
$shell = New-Object -ComObject WScript.Shell
$links = @(
    @{Path=(Join-Path $ProgramsDirectory 'IndexDesk.lnk'); Script=$main; Args=('-B "'+$main+'"')},
    @{Path=(Join-Path $StartupDirectory 'IndexDesk 搜索热键.lnk'); Script=$helper; Args=('-B "'+$helper+'"')}
)
if ($DataDirectory) {
    $dataPath = [IO.Path]::GetFullPath($DataDirectory)
    $quotedData = '"' + ($dataPath -replace '(\\+)$','$1$1') + '"'
    $links[0].Args += ' --data-dir ' + $quotedData
    $links[1].Args += ' ' + $quotedData
}
$selected = if ($EnableStartupHotkeys -or $RemoveShortcuts) { $links } else { @($links[0]) }
foreach ($link in $selected) {
    if (Test-Path -LiteralPath $link.Path) {
        $existing = $shell.CreateShortcut($link.Path)
        if ($existing.TargetPath -ne $pythonw -or $existing.Arguments.IndexOf(('"'+$link.Script+'"'),[StringComparison]::OrdinalIgnoreCase) -lt 0) {
            throw "已有同名快捷方式指向其他安装位置，请检查 $($link.Path)"
        }
    }
}
if ($RemoveShortcuts) {
    foreach ($link in $links) {
        if (Test-Path -LiteralPath $link.Path) { Remove-Item -LiteralPath $link.Path }
    }
    Write-Host '已移除当前安装的菜单和登录启动入口。已运行的热键助手将在注销时退出。'
    return
}
if (-not (Test-Path -LiteralPath $python)) {
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($launcher) {
        & $launcher.Source -3.12 -m venv $venv
    } else {
        $interpreter = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue
        if (-not $interpreter) { throw '请先安装 Python 3.12，再运行安装脚本。' }
        & $interpreter.Source -c 'import sys; sys.exit(sys.version_info[:2] != (3,12))'
        if ($LASTEXITCODE) { throw '请先安装 Python 3.12，再运行安装脚本。' }
        & $interpreter.Source -m venv $venv
    }
    if ($LASTEXITCODE -or -not (Test-Path -LiteralPath $python)) { throw '无法创建 Python 3.12 虚拟环境。' }
}
& $python -m pip --disable-pip-version-check install -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE) { throw '依赖安装失败。检查网络或 pip 软件源后可以重试。' }
Push-Location -LiteralPath $PSScriptRoot
try {
    & $python -B -c 'import webview, desktop, launcher_hotkey'
    if ($LASTEXITCODE) { throw '应用依赖检查失败。' }
} finally { Pop-Location }
foreach ($link in $selected) {
    $directory = Split-Path -Parent $link.Path
    [void][IO.Directory]::CreateDirectory($directory)
    $tempLink = Join-Path $directory ([Guid]::NewGuid().ToString() + '.lnk')
    try {
        $entry = $shell.CreateShortcut($tempLink)
        $entry.TargetPath = $pythonw
        $entry.Arguments = $link.Args
        $entry.WorkingDirectory = $PSScriptRoot
        $entry.Save()
        if ([IO.File]::Exists($link.Path)) {
            [IO.File]::Replace($tempLink,$link.Path,[System.Management.Automation.Language.NullString]::Value)
        } else {
            [IO.File]::Move($tempLink,$link.Path)
        }
    } finally {
        if (Test-Path -LiteralPath $tempLink) { Remove-Item -LiteralPath $tempLink }
    }
}
if (-not $NoStart) {
    $entry = if ($EnableStartupHotkeys) { $links[1] } else { $links[0] }
    Start-Process -FilePath $pythonw -ArgumentList $entry.Args -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
}
Write-Host '安装完成。可从开始菜单打开 IndexDesk。'
if ($EnableStartupHotkeys) { Write-Host '已启用登录时的 Ctrl+Alt+I 呼出快捷键。' }
