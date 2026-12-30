@echo off
setlocal
cd /d "%~dp0"
title NEXUS - Transfer
"runtime\python.exe" -B -u app.py
if errorlevel 1 pause
