@echo off
REM One-click launcher for local ComfyUI (CPU torch build in venv)
cd /d "%~dp0ComfyUI"
"venv\Scripts\python.exe" main.py --cpu %*
pause
