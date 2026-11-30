# BatchPilot — Full Automated Test Suite Runner (Windows)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$mingw = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\BrechtSanders.WinLibs*" -Recurse -Directory -Filter "bin" -ErrorAction SilentlyContinue | Where-Object { Test-Path (Join-Path $_.FullName "gcc.exe") } | Select-Object -First 1
if ($mingw) { $env:Path = "$($mingw.FullName);$env:Path" }
if (Test-Path "$env:USERPROFILE\.cargo\bin") { $env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path" }

Write-Host "=== Running Rust Core Unit & Integration Tests ==="
Push-Location "core\rust"
cargo build
cargo test
Pop-Location

Write-Host "=== Running Python Workers, IPC Integration & PySide6 UI Tests ==="
.\.venv\Scripts\python.exe -m pytest -c workers\python\pyproject.toml -v
