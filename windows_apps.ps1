param([Parameter(Mandatory=$true)][string]$InputFile, [switch]$VerifyMoved)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$requests = Get-Content -LiteralPath $InputFile -Raw -Encoding UTF8 | ConvertFrom-Json
if ($VerifyMoved) {
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1') -ErrorAction Stop
    $publishers = @{}
    foreach ($branch in 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
            'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
            'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall') {
        foreach ($app in Get-ItemProperty -Path ($branch + '\*') -ErrorAction SilentlyContinue) {
            if (!$app.Publisher) { continue }
            $icon = ([string]$app.DisplayIcon -replace ',\s*-?\d+\s*$','').Trim().Trim('"')
            $iconRoot = $null
            if ($icon -match '^[a-z]:\\') {
                try { $iconRoot = [IO.Path]::GetDirectoryName($icon) } catch [ArgumentException] { }
            }
            foreach ($folder in @($app.InstallLocation, $iconRoot)) {
                if (!$folder) { continue }
                $key = ([Environment]::ExpandEnvironmentVariables($folder)).TrimEnd('\')
                if (!$publishers.ContainsKey($key)) { $publishers[$key] = @{} }
                $publishers[$key][([string]$app.Publisher).Trim()] = $true
            }
        }
    }
    $verified = @(foreach ($candidate in $requests) {
        $owner = $publishers[[IO.Path]::GetDirectoryName($candidate.oldTarget)]
        if (!$owner -or $owner.Count -ne 1) { continue }
        try {
            $product = [Diagnostics.FileVersionInfo]::GetVersionInfo($candidate.path)
            if ($product.ProductName -ne $candidate.name -or !$product.CompanyName -or !$owner.ContainsKey($product.CompanyName.Trim())) { continue }
            $signature = Get-AuthenticodeSignature -LiteralPath $candidate.path -ErrorAction Stop
            if ($signature.Status -eq 'Valid' -and $signature.SignerCertificate) {
                $signer = $signature.SignerCertificate.GetNameInfo('SimpleName', $false)
                if ($owner.ContainsKey($signer)) { $candidate.path }
            }
        } catch { continue }
    })
    ConvertTo-Json -InputObject $verified -Compress
    return
}
$shell = New-Object -ComObject WScript.Shell
$shellApp = New-Object -ComObject Shell.Application
$menuRoots = @([Environment]::GetFolderPath('CommonPrograms'), [Environment]::GetFolderPath('Programs')) |
    Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') + '\' }
$folders = @{}
$packageIcons = @{}

function Get-PackageIconId([string]$location) {
    # Match the manifest executable, even when the shortcut names an older package version.
    if ($location -notmatch '^\s*"?([^"]+?\.exe)"?(?:,\s*0)?\s*$') { return $null }
    $iconPath = [Environment]::ExpandEnvironmentVariables($Matches[1])
    if ($iconPath -notmatch '\\WindowsApps\\([^\\]+)\\(.+)$') { return $null }
    $package = $Matches[1]
    $relative = $Matches[2]
    if ($package -notmatch '^([a-z0-9.-]+)_(?:\d+\.){3}\d+_(?:x86|x64|arm|arm64|neutral)_[^_]*_([a-z0-9]{13})$') { return $null }
    $identity = $Matches[1]
    $family = $identity + '_' + $Matches[2]
    if (-not $packageIcons.ContainsKey($family)) {
        $icons = @{}
        try {
            $installed = @(Get-AppxPackage -Name $identity -ErrorAction Stop | Where-Object PackageFamilyName -eq $family)
            if ($installed.Count -eq 1) {
                $manifest = Get-AppxPackageManifest -Package $installed[0].PackageFullName -ErrorAction Stop
                foreach ($app in $manifest.Package.Applications.Application) {
                    if (-not $app.Executable -or -not $app.Id) { continue }
                    $exe = ([string]$app.Executable).Replace('/', '\')
                    if ($icons.ContainsKey($exe)) { $icons[$exe] = $null }
                    else { $icons[$exe] = $family + '!' + $app.Id }
                }
            }
        } catch { }
        $packageIcons[$family] = $icons
    }
    return $packageIcons[$family][$relative]
}

$links = @(
    foreach ($shortcutPath in $requests) {
        try {
            $link = $shell.CreateShortcut($shortcutPath)
            $item = $null
            foreach ($root in $menuRoots) {
                if (!$shortcutPath.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) { continue }
                $parent = [IO.Path]::GetDirectoryName($shortcutPath)
                if (!$folders.ContainsKey($parent)) { $folders[$parent] = $shellApp.Namespace($parent) }
                if ($folders[$parent]) { $item = $folders[$parent].ParseName([IO.Path]::GetFileName($shortcutPath)) }
                break
            }
            $displayName = $null
            $appId = $null
            if ($item) {
                $displayName = $item.Name -replace '(?i)\.lnk$',''
                $appId = $item.ExtendedProperty('System.AppUserModel.ID')
            }
            [pscustomobject]@{
                path = $shortcutPath
                displayName = $displayName
                appId = $appId
                target = $link.TargetPath
                arguments = $link.Arguments
                icon = $link.IconLocation
                packageIconId = Get-PackageIconId $link.IconLocation
            }
        } catch {
            [pscustomobject]@{path = $shortcutPath; target = ''; arguments = ''; icon = ''}
        }
    }
)
$apps = @()
$appsError = $null
try {
    $apps = @(Get-StartApps -ErrorAction Stop | Select-Object Name, AppID)
    $registrations = @{}
    foreach ($item in $shellApp.Namespace('shell:AppsFolder').Items()) {
        $id = $item.ExtendedProperty('System.AppUserModel.ID')
        if ($id) { $registrations[$id] = $item }
    }
    foreach ($app in $apps) {
        $item = $registrations[$app.AppID]
        if (!$item) { continue }
        $app | Add-Member -NotePropertyName shellTarget -NotePropertyValue $item.ExtendedProperty('System.Link.TargetParsingPath')
        $app | Add-Member -NotePropertyName arguments -NotePropertyValue $item.ExtendedProperty('System.Link.Arguments')
    }
} catch {
    $appsError = $_.Exception.Message
}
[pscustomobject]@{links = $links; apps = $apps; appsError = $appsError} | ConvertTo-Json -Compress -Depth 4
