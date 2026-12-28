# Interactive local signing helper for Luma Android v0.1.0-beta.3 (versionCode 14).
# Reuses the existing release keystore via android/build.py --prompt.
# NEVER hardcodes passwords, aliases, or private key material.
param(
    [Parameter(Mandatory = $true)]
    [string]$KeystorePath,
    [Parameter(Mandatory = $true)]
    [string]$KeyAlias
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $KeystorePath -PathType Leaf)) {
    throw "Keystore file not found: $KeystorePath"
}

$env:ANDROID_HOME = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "E:\AndroidSdk" }
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME

$javaCmd = Get-Command java.exe -ErrorAction Stop
$env:JAVA_HOME = Split-Path (Split-Path $javaCmd.Source -Parent) -Parent

$env:LUMA_ANDROID_KEYSTORE = (Resolve-Path -LiteralPath $KeystorePath).Path
$env:LUMA_ANDROID_ALIAS = $KeyAlias
$env:LUMA_ANDROID_CERT_SHA256 = "8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A"

try {
    & "E:\link\.venv\Scripts\python.exe" "E:\link\android\build.py" --variant Release --prompt
    if ($LASTEXITCODE -ne 0) { throw "android/build.py failed with exit code $LASTEXITCODE" }
} finally {
    Remove-Item Env:LUMA_ANDROID_STORE_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:LUMA_ANDROID_KEY_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:LUMA_ANDROID_KEYSTORE -ErrorAction SilentlyContinue
    Remove-Item Env:LUMA_ANDROID_ALIAS -ErrorAction SilentlyContinue
}
