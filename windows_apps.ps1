param([Parameter(Mandatory=$true)][string]$InputFile)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$requests = Get-Content -LiteralPath $InputFile -Raw -Encoding UTF8 | ConvertFrom-Json
$shell = New-Object -ComObject WScript.Shell
$links = @(
    foreach ($shortcutPath in $requests) {
        try {
            $link = $shell.CreateShortcut($shortcutPath)
            [pscustomobject]@{
                path = $shortcutPath
                target = $link.TargetPath
                arguments = $link.Arguments
                icon = $link.IconLocation
            }
        } catch {
            [pscustomobject]@{path = $shortcutPath; target = ''; arguments = ''; icon = ''}
        }
    }
)
$apps = @()
try {
    $apps = @(Get-StartApps | Select-Object Name, AppID)
} catch {
    $apps = @()
}
[pscustomobject]@{links = $links; apps = $apps} | ConvertTo-Json -Compress -Depth 4
