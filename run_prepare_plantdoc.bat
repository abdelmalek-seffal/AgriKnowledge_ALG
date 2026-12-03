@echo off
setlocal
cd /d "%~dp0"
call models\run_prepare_plantdoc.bat
exit /b %errorlevel%
