@echo off
rem Starts the assistant and opens it in the web browser. Close this window to stop it.
cd /d "%~dp0"
set PYTHONUTF8=1
title AI assistant - keep this window open
if not exist .venv\Scripts\python.exe (
  echo The assistant isn't installed yet. Double-click setup.bat first.
  pause
  exit /b 1
)
echo Starting... The assistant opens in your web browser in a moment.
echo Keep this window open while you use it. Close it to stop the assistant.
echo.
.venv\Scripts\python server.py
pause
