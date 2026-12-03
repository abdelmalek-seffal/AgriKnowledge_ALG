@echo off
setlocal
for %%I in ("%~dp0..") do set "PROJECT_ROOT=%%~fI"
cd /d "%PROJECT_ROOT%"

echo ==========================================
echo AgriVision AI - PlantDoc Dataset Preparer
echo ==========================================

set "PYTHON=%PROJECT_ROOT%\.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"

"%PYTHON%" --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not available in the project environment or PATH.
    echo Install Python 3.10+ and enable Add Python to PATH.
    pause
    exit /b 1
)

echo.
echo [1/2] Checking the preparation dependency...
"%PYTHON%" -c "import PIL" >nul 2>&1
if errorlevel 1 (
    echo Pillow is missing. Installing the preparation dependency...
    "%PYTHON%" -m pip install -r models\requirements-plantdoc.txt
    if errorlevel 1 (
        echo [ERROR] Dependency installation failed.
        pause
        exit /b 1
    )
)

echo.
echo [2/2] Downloading and preparing PlantDoc dataset...
"%PYTHON%" models\tools\prepare_plantdoc.py
if errorlevel 1 (
    echo.
    echo [ERROR] Dataset preparation did not finish.
    pause
    exit /b 1
)

echo.
echo [SUCCESS] Dataset preparation command finished. See messages above.
echo Open datasets\plant_disease_plantdoc\data.yaml
pause
