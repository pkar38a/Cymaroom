@echo off
title CymaRoom
cd /d "%~dp0"
set PYTHONUTF8=1
py -3 --version >nul 2>&1
if errorlevel 1 (
  echo Python was not found. Install it from python.org and run this file again.
  pause
  exit /b
)
py -3 -c "import numpy, scipy, numba, matplotlib, reportlab" >nul 2>&1
if errorlevel 1 py -3 -m pip install -r requirements.txt
py -3 app.py
pause
