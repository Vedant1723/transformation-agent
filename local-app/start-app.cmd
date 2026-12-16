@echo off
title Transformation Agent
cd /d "%~dp0.."
if not exist "backend\.venv\Scripts\python.exe" (
  echo Creating the Python environment. This happens once.
  py -3.13 -m venv backend\.venv
)
if not exist "backend\.venv\Scripts\python.exe" (
  echo Python 3.13 was not found. Install it from https://www.python.org and try again.
  pause
  exit /b 1
)
"backend\.venv\Scripts\python.exe" "local-app\start_app.py" %*
echo.
pause
