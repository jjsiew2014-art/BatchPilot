# End-to-End Windows x86_64 Release Build Script for YT Batch Studio v1.1.1
param(
    [string]$BuildOutput = "build\windows",
    [string]$DistOutput = "dist\windows",
    [string]$ReleaseFileName = "BatchPilot_v1.1.1_windows_x64_setup.exe"
)
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$BuildDir = Join-Path $RepoRoot $BuildOutput
$DistDir = Join-Path $RepoRoot $DistOutput
$SpecPath = Join-Path $PSScriptRoot "ytbs_desktop.spec"
$InstallerEntry = Join-Path $PSScriptRoot "installer_entry.py"

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$VenvPyInstaller = Join-Path $RepoRoot ".venv\Lib\site-packages\PyInstaller"
$PyInstallerPython = if ($env:YTBS_PYINSTALLER_PYTHON) {
    $env:YTBS_PYINSTALLER_PYTHON
} elseif ((Test-Path $VenvPython) -and (Test-Path $VenvPyInstaller)) {
    $VenvPython
} else {
    throw "Install packaging dependencies in the project venv: .venv\Scripts\python.exe -m pip install -e 'workers/python[desktop,dev,packaging]'. Do not mix global PyInstaller with venv Qt libraries."
}
# Both analysis hooks and application modules must resolve from this interpreter.
& $PyInstallerPython -c "import sys, PyInstaller, PySide6; print('Build Python:', sys.executable); print('PyInstaller:', PyInstaller.__version__, 'PySide6:', PySide6.__version__)"
if ($LASTEXITCODE -ne 0) { throw "Selected build interpreter is missing PyInstaller or PySide6" }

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

Write-Host "[3.6/5] Verifying packaged UI startup and native multimedia initialization..."
$SmokeDir = Join-Path $BuildDir "startup_smoke"
New-Item -ItemType Directory -Force -Path $SmokeDir | Out-Null
$SmokeResult = Join-Path $SmokeDir "result.json"
$PreviousDataDir = $env:YTBS_DATA_DIR
$PreviousCoreBin = $env:YTBS_CORE_BIN
try {
    $env:YTBS_DATA_DIR = Join-Path $SmokeDir "appdata"
    $env:YTBS_CORE_BIN = ""
    & $PyInstallerPython -c "import json,subprocess,sys; from pathlib import Path; exe,report=sys.argv[1:]; subprocess.run([exe,'--startup-smoke-test',report],check=True,timeout=60); r=json.loads(Path(report).read_text(encoding='utf-8')); print(r); assert r['status']=='PASS' and r['preview_count']>0 and r['preview_backends_available'] and r['core_connected'], r" $AppExe $SmokeResult
    if ($LASTEXITCODE -ne 0) { throw "Frozen UI/multimedia startup test failed; refusing to publish installer" }
} finally {
    $env:YTBS_DATA_DIR = $PreviousDataDir
    $env:YTBS_CORE_BIN = $PreviousCoreBin
}

Write-Host "[4/5] Building Self-Contained Windows Setup/Upgrade/Uninstall EXE..."
$PayloadZip = Join-Path $BuildDir "YTBatchStudio_payload.zip"
if (Test-Path $PayloadZip) { Remove-Item -Force $PayloadZip }
# Compress-Archive opens source files with exclusive sharing and can fail just
# after smoke testing a native EXE (or while antivirus scans it). Python's normal
# read-sharing semantics avoid this Windows file-lock race.
& $PyInstallerPython -c "import sys,zipfile; from pathlib import Path; root=Path(sys.argv[1]); target=Path(sys.argv[2]); z=zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6); [z.write(p,p.relative_to(root).as_posix()) for p in sorted(root.rglob('*')) if p.is_file()]; z.close()" $AppOutDir $PayloadZip
if ($LASTEXITCODE -ne 0) { throw "Failed to create installer payload archive" }

$SetupIcon = Join-Path $RepoRoot "apps\desktop\ui\assets\batchpilot_icon.ico"
& $PyInstallerPython -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --icon $SetupIcon `
    --name "YTBatchStudio-1.1.1-win64-setup-UNSIGNED" `
    --distpath $DistDir `
    --workpath (Join-Path $BuildDir "pyinstaller_setup") `
    --specpath $BuildDir `
    --add-data "$PayloadZip;." `
    --add-data "$SetupIcon;." `
    $InstallerEntry
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$SetupExe = Join-Path $DistDir "YTBatchStudio-1.1.1-win64-setup-UNSIGNED.exe"
if (-not (Test-Path $SetupExe)) {
    throw "Setup EXE missing at $SetupExe"
}

$ReleaseDir = Join-Path $RepoRoot "release"
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
$ReleaseSetupExe = Join-Path $ReleaseDir $ReleaseFileName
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
    "$HashSetup *YTBatchStudio-1.1.1-win64-setup-UNSIGNED.exe"
) | Set-Content -Path (Join-Path $DistDir "SHA256SUMS-UNSIGNED.txt") -Encoding UTF8
$ReleaseChecksumFile = if ($ReleaseFileName -eq "BatchPilot_v1.1.1_windows_x64_setup.exe") { "SHA256SUMS.txt" } else { $ReleaseFileName + ".sha256" }
@(
    "$HashReleaseSetup *$ReleaseFileName"
) | Set-Content -Path (Join-Path $ReleaseDir $ReleaseChecksumFile) -Encoding UTF8

Write-Host "Windows UNSIGNED build complete:"
Write-Host "  App Dir  : $AppOutDir"
Write-Host "  Setup EXE: $SetupExe"
Write-Host "  Release  : $ReleaseSetupExe"
Write-Host "  Checksums: $(Join-Path $DistDir 'SHA256SUMS-UNSIGNED.txt')"
