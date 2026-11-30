@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [YT Batch Studio] Python virtual environment not found.
    echo Running first-time setup...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup_dev.ps1"
    if errorlevel 1 (
        echo.
        echo [ERROR] Setup failed. Please check the output above.
        pause
        exit /b 1
    )
)

if not exist "core\rust\target\debug\ytbs-core.exe" if not exist "core\rust\target\release\ytbs-core.exe" (
    echo [YT Batch Studio] Rust Core binary not found. Building...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_desktop.ps1" %*
    set "EXIT_CODE=%ERRORLEVEL%"
    if not "%EXIT_CODE%"=="0" (
        echo.
        echo [ERROR] YT Batch Studio exited with code %EXIT_CODE%.
        pause
    )
    exit /b %EXIT_CODE%
)

".venv\Scripts\python.exe" "apps\desktop\main.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] YT Batch Studio exited with code %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
