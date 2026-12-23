param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
function Assert-LocalFolder($path) {
    $item = Get-Item -LiteralPath $path -Force
    if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unsafe directory: $path" }
}
$base = Join-Path $root 'archives'
if ($Apply -and !(Test-Path $base)) { New-Item -ItemType Directory $base | Out-Null }
if (Test-Path $base) { Assert-LocalFolder $base }
foreach ($group in 'source','logs') {
    $folder = Join-Path $base $group
    if ($group -eq 'source') {
        $files = @(Get-ChildItem $root -File -Filter 'Link-*.zip')
        if (Test-Path $base) { $files += @(Get-ChildItem $base -File -Filter 'Link-*.zip') }
    } else {
        $build = Join-Path $root 'build'
        if (!(Test-Path $build)) { continue }
        Assert-LocalFolder $build
        $files = @(Get-ChildItem $build -File -Filter '*.log')
    }
    if ($Apply -and $files.Count -and !(Test-Path $folder)) { New-Item -ItemType Directory $folder | Out-Null }
    if (Test-Path $folder) { Assert-LocalFolder $folder }
    foreach ($file in $files) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $dest = Join-Path $folder $file.Name
        if (Test-Path -LiteralPath $dest) { throw "Already exists: $dest" }
        $hash = (Get-FileHash -LiteralPath $file.FullName).Hash
        if ($Apply) {
            Move-Item -LiteralPath $file.FullName -Destination $dest
            if ((Get-FileHash -LiteralPath $dest).Hash -ne $hash) { throw "Hash mismatch: $dest" }
        }
        [pscustomobject]@{From=$file.FullName;To=$dest;SHA256=$hash;Applied=[bool]$Apply}
    }
}
