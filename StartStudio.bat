@echo off
cd /d "%~dp0"
py -3 doug.py --studio
if errorlevel 1 pause
