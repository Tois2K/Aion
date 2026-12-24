@echo off
rem Installs everything the assistant needs. Double-click it. Safe to run again any time.
setlocal
cd /d "%~dp0"
set "HERE=%~dp0"
set PYTHONUTF8=1
title AI assistant setup

if exist .venv\Scripts\python.exe goto packages

echo Looking for Python...
set "PY="
py -3 -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1 && set "PY=python"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY="%LocalAppData%\Programs\Python\Python312\python.exe""

if not defined PY (
  echo Python isn't installed. Installing it now with winget - Windows may ask for permission.
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY="%LocalAppData%\Programs\Python\Python312\python.exe""
)
if not defined PY (
  echo.
  echo Couldn't install Python automatically. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during installation. Then double-click setup.bat again.
  pause
  exit /b 1
)

echo Creating a private Python environment in this folder...
%PY% -m venv .venv
if not exist .venv\Scripts\python.exe (
  echo Creating the environment failed. See the messages above.
  pause
  exit /b 1
)

:packages
echo Installing packages (takes a few minutes the first time)...
.venv\Scripts\python -m pip install --upgrade pip -q
.venv\Scripts\python -m pip install -r requirements.txt -q
if errorlevel 1 (
  echo Package installation failed. Check the internet connection and run setup.bat again.
  pause
  exit /b 1
)

echo Checking the browser the assistant uses for web pages...
.venv\Scripts\python -m playwright install chromium >nul 2>&1 || echo Couldn't download it now; Google Chrome will be used if installed.

echo Creating a desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\AI Assistant.lnk'); $s.TargetPath='%HERE%start.bat'; $s.WorkingDirectory='%HERE%'; $s.IconLocation='%SystemRoot%\System32\shell32.dll,43'; $s.Save()" >nul 2>&1

echo.
echo All done. Start it with "AI Assistant" on the desktop, or by double-clicking start.bat.
pause
