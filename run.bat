@echo off
rem encoding: GBK-936 + CRLF. Do not re-save as UTF-8 or LF.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [!] 还没装依赖，先双击 setup_env.bat
  pause
  exit /b 1
)

.venv\Scripts\python.exe capture.py %*
echo.
echo [i] 窗口保留，方便看报错。按任意键关闭。
pause >nul
