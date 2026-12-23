param(
    [Parameter(Mandatory=$true)][string]$Zip,
    [Parameter(Mandatory=$true)][string]$Output
)
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$archive = (Resolve-Path -LiteralPath $Zip).Path
$hashFile = "$Output.bundle.sha256.txt"
(Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() |
    Set-Content -LiteralPath $hashFile -Encoding ascii
$icon = Join-Path $PSScriptRoot '..\link_downloader\assets\luma.ico'
$flags = @("/win32icon:$icon",'/nologo','/target:winexe','/platform:x64','/optimize+','/codepage:65001','/utf8output',
    '/reference:System.IO.Compression.dll','/reference:System.IO.Compression.FileSystem.dll',
    '/reference:System.Windows.Forms.dll','/reference:System.Drawing.dll','/reference:Microsoft.CSharp.dll',
    "/resource:$archive,bundle", "/resource:$hashFile,sha256", "/out:$Output")
& $compiler @flags (Join-Path $PSScriptRoot 'WindowsSetup.cs')
if ($LASTEXITCODE -ne 0) { throw 'Setup build failed' }
Get-FileHash -LiteralPath $Output -Algorithm SHA256
