@echo off
cd /d "%~dp0"
cmake -S . -B build
if errorlevel 1 pause & exit /b 1
cmake --build build --config Release
pause
