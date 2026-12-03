@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Agri Knowledge - Local Agricultural Encyclopedia

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5000/health' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 }; exit 1 } catch { exit 1 }" >nul 2>nul
if not errorlevel 1 (
    echo The encyclopedia is already running.
    start "" "http://127.0.0.1:5000"
    exit /b 0
)

set "PYTHON_LAUNCHER="
if exist "C:\Program Files\Python312\python.exe" set "PYTHON_LAUNCHER=C:\Program Files\Python312\python.exe"
if not defined PYTHON_LAUNCHER if exist "%LocalAppData%\Programs\Python\Python310-32\python.exe" set "PYTHON_LAUNCHER=%LocalAppData%\Programs\Python\Python310-32\python.exe"
if not defined PYTHON_LAUNCHER (
    where py.exe >nul 2>nul
    if not errorlevel 1 set "PYTHON_LAUNCHER=py.exe -3"
)

if not defined PYTHON_LAUNCHER (
    echo [ERROR] Python 3 was not found.
    echo Install Python 3.10 or newer and enable "Add Python to PATH".
    pause
    exit /b 1
)

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    echo [1/3] Creating virtual environment...
    %PYTHON_LAUNCHER% -m venv ".venv"
    if errorlevel 1 goto :error
)

if not exist "%PYTHON_EXE%" (
    echo [ERROR] The virtual environment could not be created.
    goto :error
)

"%PYTHON_EXE%" -m pip --version >nul 2>nul
if errorlevel 1 (
    echo Preparing pip in the virtual environment...
    "%PYTHON_EXE%" -m ensurepip --upgrade
    if errorlevel 1 goto :error
)

"%PYTHON_EXE%" -c "import flask, PIL" >nul 2>nul
if errorlevel 1 (
    echo [2/3] Installing project dependencies...
    "%PYTHON_EXE%" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :error
) else (
    echo [2/3] Dependencies are already installed.
)

echo [3/3] Starting the local server...
if exist "server.log" del /q "server.log"
start "Agri Knowledge Server" /min cmd.exe /d /c ""%PYTHON_EXE%" "%~dp0app.py" >> "%~dp0server.log" 2>&1"

echo Waiting for the server to become ready...
set "READY="
for /L %%I in (1,1,30) do (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5000/health' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 }; exit 1 } catch { exit 1 }" >nul 2>nul
    if not errorlevel 1 (
        set "READY=1"
        goto :ready
    )
    timeout /t 1 /nobreak >nul
)

echo [ERROR] The server did not respond at http://127.0.0.1:5000 within 30 seconds.
echo Open server.log in the project folder to view the server error.
pause
exit /b 1

:ready
echo The encyclopedia is ready.
start "" "http://127.0.0.1:5000"
exit /b 0

:error
echo.
echo [ERROR] The project could not be prepared.
echo Check the messages above and your internet connection.
pause
exit /b 1
