@echo off
setlocal
cd /d "%~dp0"
start "" "runtime\pythonw.exe" -B app.py --local
start "" "runtime\pythonw.exe" -B app.py --local
