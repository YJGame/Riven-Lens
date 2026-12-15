@echo off
chcp 65001 >nul
"%~dp0.venv_build\Scripts\python.exe" "%~dp0build_local_dist.py"
pause