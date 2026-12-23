param(
    [Parameter(Mandatory=$true)][string]$ExternalKeyDir,
    [string]$KeyId = "luma-update-2026-12",
    [string]$Repo = "sonder123i/luma-downloader",
    [switch]$UploadGitHubSecret
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$py = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }

& $py (Join-Path $PSScriptRoot 'make_update_manifest.py') --generate-key-pair $ExternalKeyDir --key-id $KeyId
if ($LASTEXITCODE -ne 0) { throw 'Key generation failed.' }

$priv = Join-Path $ExternalKeyDir "$KeyId-private.pem"
$pub = Join-Path $ExternalKeyDir "$KeyId-public.pem"
$pubPem = (Get-Content -LiteralPath $pub -Raw -Encoding utf8).Trim()

$keysJsonPath = Join-Path $repoRoot 'link_downloader\assets\update-keys.json'
$payload = [ordered]@{
    schemaVersion = 1
    comment = 'Pin only ECDSA P-256 public keys here (never private keys).'
    keys = @([ordered]@{
        keyId = $KeyId
        publicKeyPem = $pubPem
    })
}
($payload | ConvertTo-Json -Depth 4) + "`n" | Set-Content -LiteralPath $keysJsonPath -Encoding utf8
Write-Output "Updated public key pin: $keysJsonPath"

if ($UploadGitHubSecret) {
    Get-Content -LiteralPath $priv -Raw -Encoding ascii | gh secret set LUMA_UPDATE_SIGNING_KEY_PEM --repo $Repo
    if ($LASTEXITCODE -ne 0) { throw 'gh secret set failed.' }
    Write-Output "Uploaded private key directly to GitHub Secret LUMA_UPDATE_SIGNING_KEY_PEM on $Repo."
} else {
    Write-Output "Next: upload private key ($priv) manually to GitHub Secret LUMA_UPDATE_SIGNING_KEY_PEM."
    Write-Output "Or re-run with -UploadGitHubSecret (never commit or paste private keys into chat)."
}
