# Build the optional, private WeChat Channels authorization window for Windows x64.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = '1.0.3537.50'
$archive = "microsoft.web.webview2.$version.nupkg"
$downloads = New-Item -ItemType Directory -Force -Path (Join-Path $root '.tools/downloads')
$pkg = Join-Path $downloads.FullName $archive
if (-not (Test-Path -LiteralPath $pkg)) {
    Invoke-WebRequest -Uri "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/$archive" -OutFile $pkg
}
if ((Get-FileHash -LiteralPath $pkg).Hash -ne '5EA526BBD728ADDA0DA4D31219267E96460494A427E4894C4E09D9F320F4B9AA') {
    throw 'WebView2 SDK checksum mismatch'
}
$out = (New-Item -ItemType Directory -Force -Path (Join-Path $root '.tools/channels')).FullName
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($pkg)
try {
    foreach ($entry in 'lib/net462/Microsoft.Web.WebView2.Core.dll','lib/net462/Microsoft.Web.WebView2.WinForms.dll','runtimes/win-x64/native/WebView2Loader.dll','NOTICE.txt','LICENSE.txt') {
        $member = $zip.GetEntry($entry)
        [IO.Compression.ZipFileExtensions]::ExtractToFile($member, (Join-Path $out $member.Name), $true)
    }
} finally { $zip.Dispose() }
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
Push-Location -LiteralPath $out
try {
    & $compiler /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ /out:LumaChannels.exe /reference:Microsoft.Web.WebView2.Core.dll,Microsoft.Web.WebView2.WinForms.dll,System.Web.Extensions.dll,System.Net.Http.dll,System.Web.dll,System.Windows.Forms.dll,System.Drawing.dll (Join-Path $PSScriptRoot 'ChannelsWindow.cs')
    if ($LASTEXITCODE -ne 0) { throw 'Failed to compile LumaChannels' }
    & $compiler /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ /out:LumaSites.exe /reference:Microsoft.Web.WebView2.Core.dll,Microsoft.Web.WebView2.WinForms.dll,System.Web.Extensions.dll,System.Web.dll,System.Windows.Forms.dll,System.Drawing.dll (Join-Path $PSScriptRoot 'SitesWindow.cs')
    if ($LASTEXITCODE -ne 0) { throw 'Failed to compile LumaSites' }
} finally { Pop-Location }
