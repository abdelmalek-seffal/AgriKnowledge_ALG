@echo off
chcp 65001 >nul
title AgriVision AI
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating Python environment...
  py -3 -m venv .venv
  if errorlevel 1 python -m venv .venv
)
set "PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo Python virtual environment could not be created.
  pause
  exit /b 1
)
echo [2/3] Installing core dependencies...
"%PYTHON%" -m pip install --upgrade pip
if errorlevel 1 (
  echo Pip upgrade failed.
  pause
  exit /b 1
)
"%PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed.
  pause
  exit /b 1
)
if not exist data mkdir data
if not exist uploads mkdir uploads
if not exist models mkdir models
echo [3/3] Starting AgriVision AI...
echo Open http://127.0.0.1:8000
"%PYTHON%" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pause
