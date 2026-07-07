@echo off
REM One-click launcher for the local Server (request router -> hython)
cd /d "%~dp0Server"
python server.py %*
pause
