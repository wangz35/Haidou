@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0Haidou.exe" (
  "%~dp0Haidou.exe" %*
) else if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%~dp0main.py" %*
) else (
  echo Please follow README.md to create .venv first.
  pause
  exit /b 1
)
if errorlevel 1 pause
