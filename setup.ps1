param(
    [string]$BootstrapPython = "python"
)

$ErrorActionPreference = "Stop"
$uvVersion = "0.13.13"
$toolDir = Join-Path $PSScriptRoot ".tools"
$uvDir = Join-Path $toolDir "uv"
$uv = Join-Path $uvDir "bin\uv.exe"
$originalPythonDir = $env:UV_PYTHON_INSTALL_DIR
$originalCacheDir = $env:UV_CACHE_DIR

Push-Location -LiteralPath $PSScriptRoot
try {
    $installedVersion = if (Test-Path -LiteralPath $uv) { & $uv --version }
    if (-not $installedVersion -or $installedVersion -notmatch "^uv $([regex]::Escape($uvVersion))(\s|$)") {
        & $BootstrapPython -m pip --disable-pip-version-check --no-cache-dir install --upgrade --target $uvDir "uv==$uvVersion"
        if ($LASTEXITCODE -ne 0) { throw "Could not install uv." }
    }

    $env:UV_PYTHON_INSTALL_DIR = Join-Path $toolDir "python"
    $env:UV_CACHE_DIR = Join-Path $toolDir "uv-cache"
    & $uv sync --locked --managed-python
    if ($LASTEXITCODE -ne 0) { throw "Could not sync the locked Python environment." }

    $projectPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
    & $projectPython scripts/fetch_engines.py
    if ($LASTEXITCODE -ne 0) { throw "Could not prepare the engine binaries." }

    & (Join-Path $PSScriptRoot "scripts/build_channels.ps1")

    & $projectPython scripts/check.py
    if ($LASTEXITCODE -ne 0) { throw "Development smoke checks failed." }
} finally {
    $env:UV_PYTHON_INSTALL_DIR = $originalPythonDir
    $env:UV_CACHE_DIR = $originalCacheDir
    Pop-Location
}
