@echo off
chcp 65001 >nul
setlocal
set "PY_EXE=%~dp0.venv_build\Scripts\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%TEMP%\riven_lens_test_venv\Scripts\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"
"%PY_EXE%" "%~dp0build_local_dist.py"
pause
