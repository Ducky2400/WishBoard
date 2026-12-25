<#
.SYNOPSIS
  只读探测嘉立创 EDA 专业版（lceda-pro / easyeda-pro）安装：位置、发行版、版本、是否在 PATH。

.DESCRIPTION
  不需要 Python、不需要 venv，只用 Windows PowerShell（5.1+ / 7+）。
  只读：不安装、不启动编辑器、不关闭会话；仅在未加 -NoProbe 时跑一次 `<exe> --help` 读版本。

  输出字段对齐官方 easyeda-cli-skill 的 detector：
  ok / distribution / edition / product / installDir / executable / command / onPath /
  version / buildId / cliCapable / ambiguous / selectedReason / installations / warnings

.PARAMETER Text
  输出人类可读摘要（默认输出 JSON）。

.PARAMETER NoProbe
  不运行 `--help`，只用路径与安装目录下的 version 文件判断。

.PARAMETER Timeout
  单次探测超时秒数，默认 20。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/detect_lceda.ps1 -Text
#>
[CmdletBinding()]
param(
    [switch]$Text,
    [switch]$NoProbe,
    [int]$Timeout = 20
)

$ErrorActionPreference = 'Stop'

$editions = @{
    'lceda-pro'   = @{ edition = 'mainland';      product = 'JLCEDA Pro' }
    'easyeda-pro' = @{ edition = 'international'; product = 'EasyEDA Pro' }
}

$defaultPaths = @(
    'C:\Program Files\lceda-pro\lceda-pro.exe',
    'C:\Program Files\easyeda-pro\easyeda-pro.exe',
    'C:\Program Files (x86)\lceda-pro\lceda-pro.exe'
)

function Get-RegistryInstallDirs {
    $roots = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    $dirs = New-Object System.Collections.Generic.List[string]
    foreach ($r in $roots) {
        try {
            Get-ItemProperty -Path $r -ErrorAction SilentlyContinue | ForEach-Object {
                $name = [string]$_.DisplayName
                if ($name -match '嘉立创EDA|LCEDA|EasyEDA') {
                    $loc = [string]$_.InstallLocation
                    if ($loc) { $dirs.Add($loc.TrimEnd('\')) }
                }
            }
        } catch { }
    }
    return $dirs
}

function Get-HelpVersion {
    param([string]$Exe, [int]$TimeoutSec)
    $tmp = [System.IO.Path]::GetTempFileName()
    try {
        $p = Start-Process -FilePath $Exe -ArgumentList '--help' -NoNewWindow -PassThru `
            -RedirectStandardOutput $tmp -RedirectStandardError ([System.IO.Path]::GetTempFileName()) `
            -ErrorAction Stop
        if (-not $p.WaitForExit($TimeoutSec * 1000)) {
            try { $p.Kill() } catch { }
            return @{ version = $null; build = $null; capable = $false }
        }
        $out = Get-Content -LiteralPath $tmp -Raw -ErrorAction SilentlyContinue
        if ($out -match '(\d+\.\d+\.\d+)(?:\.([0-9a-zA-Z]{6,}))?') {
            return @{ version = $Matches[1]; build = $Matches[2]; capable = $true }
        }
        return @{ version = $null; build = $null; capable = $false }
    } catch {
        return @{ version = $null; build = $null; capable = $false }
    } finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

# ------------------------------------------------------------------ 收集候选
$cands = New-Object System.Collections.Generic.List[object]
if ($env:LCEDA_PRO_BIN -and $env:LCEDA_PRO_BIN -notmatch '\.py$') {
    $cands.Add([pscustomobject]@{ path = $env:LCEDA_PRO_BIN; source = 'env:LCEDA_PRO_BIN' })
}
foreach ($n in @('lceda-pro', 'easyeda-pro', 'lceda-pro.exe', 'easyeda-pro.exe')) {
    $c = Get-Command $n -ErrorAction SilentlyContinue
    if ($c -and $c.Source) {
        $cands.Add([pscustomobject]@{ path = $c.Source; source = "PATH:$n" })
    }
}
foreach ($p in $defaultPaths) {
    if (Test-Path -LiteralPath $p -PathType Leaf) {
        $cands.Add([pscustomobject]@{ path = $p; source = 'default-path' })
    }
}
foreach ($d in (Get-RegistryInstallDirs)) {
    foreach ($n in @('lceda-pro.exe', 'easyeda-pro.exe')) {
        $p = Join-Path $d $n
        if (Test-Path -LiteralPath $p -PathType Leaf) {
            $cands.Add([pscustomobject]@{ path = $p; source = 'registry' })
        }
    }
}

$seen = New-Object System.Collections.Generic.HashSet[string]
$installations = New-Object System.Collections.Generic.List[object]

foreach ($c in $cands) {
    $full = [System.IO.Path]::GetFullPath($c.path)
    if (-not $seen.Add($full.ToLowerInvariant())) { continue }

    $command = [System.IO.Path]::GetFileNameWithoutExtension($full).ToLowerInvariant()
    $meta = $editions[$command]
    if (-not $meta) { $meta = @{ edition = 'unknown'; product = 'unknown' } }

    $buildId = $null
    $versionFile = Join-Path ([System.IO.Path]::GetDirectoryName($full)) 'version'
    if (Test-Path -LiteralPath $versionFile -PathType Leaf) {
        $buildId = (Get-Content -LiteralPath $versionFile -Raw -ErrorAction SilentlyContinue)
        if ($buildId) { $buildId = $buildId.Trim(); if ($buildId.Length -gt 40) { $buildId = $buildId.Substring(0, 40) } }
    }

    $version = $null
    $capable = $null
    if (-not $NoProbe) {
        $h = Get-HelpVersion -Exe $full -TimeoutSec $Timeout
        $version = $h.version
        $capable = [bool]$h.capable
        if (-not $buildId -and $h.build) { $buildId = $h.build }
    }

    $onPath = [bool](Get-Command $command -ErrorAction SilentlyContinue)

    $installations.Add([pscustomobject]@{
        distribution = $command
        edition      = $meta.edition
        product      = $meta.product
        installDir   = [System.IO.Path]::GetDirectoryName($full).Replace('\', '/')
        executable   = $full.Replace('\', '/')
        command      = $command
        onPath       = $onPath
        version      = $version
        buildId      = $buildId
        cliCapable   = $capable
        source       = $c.source
    })
}

# ------------------------------------------------------------------ 选择与告警
$warnings = New-Object System.Collections.Generic.List[string]

if ($installations.Count -eq 0) {
    $res = [pscustomobject]@{
        ok            = $false
        warnings      = @('未找到桌面客户端（CLI 需 v4.1.70+）。不要自行下载安装，交给用户。')
        installations = @()
    }
} else {
    $sortProps = @(
        @{ Expression = { if ($_.distribution -eq 'lceda-pro') { 0 } else { 1 } } },
        @{ Expression = { if ($_.version) { [version]$_.version } else { [version]'0.0.0' } }; Descending = $true }
    )
    $sorted = @($installations | Sort-Object -Property $sortProps)
    $sel = $sorted[0]
    $ambiguous = (($installations | Select-Object -ExpandProperty distribution -Unique).Count -gt 1)
    if ($ambiguous) { $warnings.Add('同时装了两个发行版（lceda-pro / easyeda-pro），确认要驱动哪一个，不要混用会话') }
    if (-not $sel.onPath) { $warnings.Add('可执行文件不在 PATH：用绝对路径调用') }
    if ($sel.version) {
        $v = [version]$sel.version
        if ($v -lt [version]'4.1.70') {
            $warnings.Add("版本 $($sel.version) 低于 CLI 门槛 4.1.70，需用户升级")
        } elseif ($v -lt [version]'4.1.118') {
            $warnings.Add("版本 $($sel.version) 低于 4.1.118：没有 waitForAllDocsConsistent，需回退画布 API 并显式核对产物")
        }
    }
    $res = [pscustomobject]@{
        ok             = $true
        distribution   = $sel.distribution
        edition        = $sel.edition
        product        = $sel.product
        installDir     = $sel.installDir
        executable     = $sel.executable
        command        = $sel.command
        onPath         = $sel.onPath
        version        = $sel.version
        buildId        = $sel.buildId
        cliCapable     = $sel.cliCapable
        ambiguous      = $ambiguous
        selectedReason = [string]$sel.source + '；按国内版优先、版本高者优先'
        installations  = $installations.ToArray()
        warnings       = $warnings.ToArray()
    }
}

if ($Text) {
    if (-not $res.ok) {
        Write-Output '未找到嘉立创 EDA 专业版（lceda-pro / easyeda-pro）。请安装 v4.1.70+ 桌面客户端。'
    } else {
        Write-Output "发行版 : $($res.distribution) ($($res.edition) / $($res.product))"
        Write-Output "安装目录: $($res.installDir)"
        Write-Output "可执行  : $($res.executable)"
        Write-Output "版本    : $($res.version)  build=$($res.buildId)  cliCapable=$($res.cliCapable)"
        Write-Output "在 PATH : $($res.onPath)  双发行版: $($res.ambiguous)"
        if ($res.warnings.Count -gt 0) {
            Write-Output '告警    :'
            $res.warnings | ForEach-Object { Write-Output "  - $_" }
        }
    }
} else {
    $res | ConvertTo-Json -Depth 6
}