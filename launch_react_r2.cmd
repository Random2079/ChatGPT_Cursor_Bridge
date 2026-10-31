@echo off
REM Safe R2 launcher — DISARMED. Does not touch R1 shortcuts / ReactR1Launcher.
cd /d "%~dp0"
py -3.12 launch_react_r2.py %*
if errorlevel 1 pause
