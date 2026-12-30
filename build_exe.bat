@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup_env.bat first
  exit /b 1
)
".venv\Scripts\python.exe" -B tools\build.py %*
exit /b %errorlevel%
