@echo off
chcp 65001 >nul
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
cd /d "%~dp0"
set PYTHONUTF8=1

set "PY_EXE="
if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else if exist ".venv_build\Scripts\python.exe" (
    set "PY_EXE=.venv_build\Scripts\python.exe"
) else if exist "%TEMP%\riven_lens_test_venv\Scripts\python.exe" (
    set "PY_EXE=%TEMP%\riven_lens_test_venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if not errorlevel 1 set "PY_EXE=python"
)

if not defined PY_EXE (
    echo [ERROR] Python not found [.venv / .venv_build / riven_lens_test_venv / PATH].
    pause
    exit /b 1
)

echo ============================================================
echo   Riven Lens - Warframe Overlay [Admin]
echo   Python: %PY_EXE%
echo ============================================================
"%PY_EXE%" -u main.py
echo.
pause
