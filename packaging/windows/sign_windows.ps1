# Authenticode Code Signing Script for YT Batch Studio (Windows x64)
# Fails explicitly when signing certificate or signtool.exe is unavailable (never fakes signing).
param(
    [Parameter(Mandatory=$false)]
    [string]$TargetDir = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if ([string]::IsNullOrWhiteSpace($TargetDir)) {
    $TargetDir = Join-Path $RepoRoot "dist\windows"
}

$CertPfx = $env:YTBS_SIGN_CERT_PFX
$CertPass = $env:YTBS_SIGN_CERT_PASSWORD
$TimestampUrl = if ($env:YTBS_TIMESTAMP_URL) { $env:YTBS_TIMESTAMP_URL } else { "http://timestamp.digicert.com" }

$Signtool = Get-Command signtool.exe -ErrorAction SilentlyContinue
if (-not $Signtool) {
    Write-Error "BLOCKED: signtool.exe (Windows SDK) is not installed on this machine. Cannot sign artifacts."
    exit 1
}
if ([string]::IsNullOrWhiteSpace($CertPfx) -or -not (Test-Path $CertPfx)) {
    Write-Error "BLOCKED: Set YTBS_SIGN_CERT_PFX to a valid EV/OV Authenticode .pfx code-signing certificate."
    exit 1
}

$Targets = @(
    (Join-Path $TargetDir "YTBatchStudio\YTBatchStudio.exe"),
    (Join-Path $TargetDir "YTBatchStudio\_internal\bin\ytbs-core.exe"),
    (Join-Path $TargetDir "YTBatchStudio-1.0.2-win64-setup-UNSIGNED.exe")
)

foreach ($File in $Targets) {
    if (-not (Test-Path $File)) {
        Write-Warning "Skipping missing artifact: $File"
        continue
    }
    Write-Host "Signing $File..."
    & $Signtool.Source sign /f $CertPfx /p $CertPass /fd SHA256 /tr $TimestampUrl /td SHA256 $File
    if ($LASTEXITCODE -ne 0) {
        Write-Error "signtool failed for $File"
        exit $LASTEXITCODE
    }
}
Write-Host "Authenticode signing complete."
