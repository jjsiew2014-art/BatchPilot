# BatchPilot — Windows Development Setup Script
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "1. Creating Python virtual environment (.venv)..."
if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

Write-Host "2. Installing pinned Python dependencies (workers, PySide6, pytest)..."
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".\workers\python[desktop,dev]"

Write-Host "2b. Installing Playwright Chromium browser binary..."
.\.venv\Scripts\python.exe -m playwright install chromium

Write-Host "3. Building Rust Core Engine..."
$mingw = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\BrechtSanders.WinLibs*" -Recurse -Directory -Filter "bin" -ErrorAction SilentlyContinue | Where-Object { Test-Path (Join-Path $_.FullName "gcc.exe") } | Select-Object -First 1
if ($mingw) { $env:Path = "$($mingw.FullName);$env:Path" }
if (Test-Path "$env:USERPROFILE\.cargo\bin") { $env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path" }

Push-Location "core\rust"
cargo build
Pop-Location

Write-Host "Setup complete. Run .\scripts\run_desktop.ps1 to launch BatchPilot."
