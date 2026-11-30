# BatchPilot — Windows Launch Script
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not (Test-Path "core\rust\target\debug\ytbs-core.exe") -and -not (Test-Path "core\rust\target\release\ytbs-core.exe")) {
    Write-Host "Rust Core binary not found — building..."
    $mingw = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\BrechtSanders.WinLibs*" -Recurse -Directory -Filter "bin" -ErrorAction SilentlyContinue | Where-Object { Test-Path (Join-Path $_.FullName "gcc.exe") } | Select-Object -First 1
    if ($mingw) { $env:Path = "$($mingw.FullName);$env:Path" }
    if (Test-Path "$env:USERPROFILE\.cargo\bin") { $env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path" }
    Push-Location "core\rust"
    cargo build
    Pop-Location
}

.\.venv\Scripts\python.exe apps\desktop\main.py @args
