# End-to-End Windows x86_64 Release Build Script for YT Batch Studio v1.0.0
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$BuildDir = Join-Path $RepoRoot "build\windows"
$DistDir = Join-Path $RepoRoot "dist\windows"
$SpecPath = Join-Path $PSScriptRoot "ytbs_desktop.spec"
$InstallerEntry = Join-Path $PSScriptRoot "installer_entry.py"

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$VenvPyInstaller = Join-Path $RepoRoot ".venv\Lib\site-packages\PyInstaller"
$PyInstallerPython = if ($env:YTBS_PYINSTALLER_PYTHON) {
    $env:YTBS_PYINSTALLER_PYTHON
} elseif ((Test-Path $VenvPython) -and (Test-Path $VenvPyInstaller)) {
    $VenvPython
} else {
    "python"
}

Write-Host "[1/5] Building Rust Core Engine (--release)..."
cargo build --release --manifest-path (Join-Path $RepoRoot "core\rust\Cargo.toml")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$CoreReleaseBin = Join-Path $RepoRoot "core\rust\target\release\ytbs-core.exe"
if (-not (Test-Path $CoreReleaseBin)) {
    throw "Release binary missing at $CoreReleaseBin"
}

Write-Host "[2/5] Preparing Windows build/dist directories..."
if (Test-Path $BuildDir) { Remove-Item -Recurse -Force $BuildDir }
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

$AppOutDir = Join-Path $DistDir "YTBatchStudio"
if (Test-Path $AppOutDir) { Remove-Item -Recurse -Force $AppOutDir }

Write-Host "[3/5] Packaging Desktop + Workers + Rust Core via PyInstaller..."
& $PyInstallerPython -m PyInstaller `
    --noconfirm `
    --clean `
    --distpath $DistDir `
    --workpath (Join-Path $BuildDir "pyinstaller_app") `
    $SpecPath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$AppExe = Join-Path $AppOutDir "YTBatchStudio.exe"
if (-not (Test-Path $AppExe)) {
    throw "Packaged desktop EXE missing at $AppExe"
}

Write-Host "[3.5/5] Running Release Privacy Audit on packaged directory..."
& $PyInstallerPython (Join-Path $RepoRoot "packaging\privacy_audit.py") $AppOutDir
if ($LASTEXITCODE -ne 0) {
    throw "Release privacy audit failed: personal or runtime data detected in $AppOutDir"
}

Write-Host "[4/5] Building Self-Contained Windows Setup/Upgrade/Uninstall EXE..."
$PayloadZip = Join-Path $BuildDir "YTBatchStudio_payload.zip"
if (Test-Path $PayloadZip) { Remove-Item -Force $PayloadZip }
Compress-Archive -Path (Join-Path $AppOutDir "*") -DestinationPath $PayloadZip -CompressionLevel Optimal

$SetupIcon = Join-Path $RepoRoot "apps\desktop\ui\assets\batchpilot_icon.ico"
& $PyInstallerPython -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --icon $SetupIcon `
    --name "YTBatchStudio-1.0.0-win64-setup-UNSIGNED" `
    --distpath $DistDir `
    --workpath (Join-Path $BuildDir "pyinstaller_setup") `
    --specpath $BuildDir `
    --add-data "$PayloadZip;." `
    --add-data "$SetupIcon;." `
    $InstallerEntry
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$SetupExe = Join-Path $DistDir "YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe"
if (-not (Test-Path $SetupExe)) {
    throw "Setup EXE missing at $SetupExe"
}

$ReleaseDir = Join-Path $RepoRoot "release"
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
$ReleaseSetupExe = Join-Path $ReleaseDir "BatchPilot_v1.0.0_setup.exe"
Copy-Item -Path $SetupExe -Destination $ReleaseSetupExe -Force

Write-Host "[5/5] Writing SHA-256 Checksums..."
$CorePackagedBin = Join-Path $AppOutDir "_internal\bin\ytbs-core.exe"
$HashApp = (Get-FileHash -Path $AppExe -Algorithm SHA256).Hash
$HashCore = (Get-FileHash -Path $CorePackagedBin -Algorithm SHA256).Hash
$HashSetup = (Get-FileHash -Path $SetupExe -Algorithm SHA256).Hash
$HashReleaseSetup = (Get-FileHash -Path $ReleaseSetupExe -Algorithm SHA256).Hash
@(
    "$HashApp *YTBatchStudio\YTBatchStudio.exe",
    "$HashCore *YTBatchStudio\_internal\bin\ytbs-core.exe",
    "$HashSetup *YTBatchStudio-1.0.0-win64-setup-UNSIGNED.exe"
) | Set-Content -Path (Join-Path $DistDir "SHA256SUMS-UNSIGNED.txt") -Encoding UTF8
@(
    "$HashReleaseSetup *BatchPilot_v1.0.0_setup.exe"
) | Set-Content -Path (Join-Path $ReleaseDir "SHA256SUMS.txt") -Encoding UTF8

Write-Host "Windows UNSIGNED build complete:"
Write-Host "  App Dir  : $AppOutDir"
Write-Host "  Setup EXE: $SetupExe"
Write-Host "  Release  : $ReleaseSetupExe"
Write-Host "  Checksums: $(Join-Path $DistDir 'SHA256SUMS-UNSIGNED.txt')"
