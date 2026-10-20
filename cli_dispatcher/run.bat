@echo off
setlocal
cd /d "%~dp0\.."
python -m cli_dispatcher
if errorlevel 1 pause
