@echo off
setlocal
for %%I in ("%~dp0..\..\..") do set "PROJECT_ROOT=%%~fI"

if not exist "%PROJECT_ROOT%\run_prepare_plantdoc.bat" (
    echo [ERROR] Could not locate the AgriVision project root.
    pause
    exit /b 1
)

call "%PROJECT_ROOT%\run_prepare_plantdoc.bat"
exit /b %errorlevel%
