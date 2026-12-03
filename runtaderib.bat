@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHON=%CD%\.venv\Scripts\python.exe"
set "TRAINER=%CD%\models\resume_plantdoc_training.py"
set "DATA=%CD%\datasets\plant_disease_plantdoc\data.yaml"
set "LAST=%CD%\runs\detect\plantdoc-30-continuation\weights\last.pt"
set "SAFE=%CD%\runs\detect\plantdoc-30-continuation\weights\last.safe.pt"

if not exist "%PYTHON%" (
  echo Python environment not found: .venv
  echo Create it and install requirements-ai.txt first.
  pause
  exit /b 1
)
if not exist "%TRAINER%" (
  echo Resume training script not found: models\resume_plantdoc_training.py
  pause
  exit /b 1
)
if not exist "%DATA%" (
  echo PlantDoc dataset config not found:
  echo %DATA%
  pause
  exit /b 1
)
if not exist "%LAST%" if not exist "%SAFE%" (
  echo No saved checkpoint found:
  echo %LAST%
  echo %SAFE%
  pause
  exit /b 1
)

echo Resuming PlantDoc training from the latest saved checkpoint...
"%PYTHON%" "%TRAINER%"
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" (
  echo Training stopped with error code %RESULT%.
  echo Run runtaderib.bat again to resume from the latest checkpoint.
)
pause
exit /b %RESULT%
