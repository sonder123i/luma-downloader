param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
function Get-CacheFiles($folder) {
    if (!(Test-Path -LiteralPath $folder)) { return }
    $dir = Get-Item -LiteralPath $folder -Force
    if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { return }
    foreach ($entry in Get-ChildItem -LiteralPath $folder -Force) {
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        if ($entry.PSIsContainer) { Get-CacheFiles $entry.FullName }
        elseif ($dir.Name -eq '__pycache__' -and $entry.Extension -eq '.pyc') { $entry }
    }
}
foreach ($name in 'link_downloader','scripts','tests','ui_next_poc') {
    foreach ($file in Get-CacheFiles (Join-Path $root $name)) {
        if ($Apply) { Remove-Item -LiteralPath $file.FullName }
        [pscustomobject]@{Path=$file.FullName;Bytes=$file.Length;Applied=[bool]$Apply}
    }
}
$tmp = Join-Path $root '.tmp'
if (!(Test-Path $tmp) -or ((Get-Item -Force $tmp).Attributes -band [IO.FileAttributes]::ReparsePoint)) { return }
$skipped = 0
foreach ($dir in Get-ChildItem -LiteralPath $tmp -Directory) {
    if ($dir.Name -cnotmatch '^[a-z0-9_]{8}$' -or $dir.LastWriteTime -gt (Get-Date).AddHours(-1) -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
    try {
        if (Get-ChildItem -LiteralPath $dir.FullName -Force) { continue }
        if ($Apply) { [IO.Directory]::Delete($dir.FullName, $false) }
        [pscustomobject]@{Path=$dir.FullName;Bytes=0;Applied=[bool]$Apply}
    } catch { $skipped++ }
}
if ($skipped) { Write-Warning "Skipped $skipped inaccessible or busy directories." }
