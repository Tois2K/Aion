@echo off
rem Downloads the newest version from GitHub and installs any new packages.
rem Your chats, memories, settings, tools and design changes are kept (they live in the data folder).
cd /d "%~dp0"
where git >nul 2>&1 || (
  echo Git isn't installed, so updates can't be downloaded automatically.
  pause
  exit /b 1
)
git pull --ff-only
if errorlevel 1 (
  echo The update couldn't be applied. Nothing was changed.
  pause
  exit /b 1
)
call setup.bat
