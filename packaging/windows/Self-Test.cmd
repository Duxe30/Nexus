@echo off
setlocal
cd /d "%~dp0"
title NEXUS 1.2.1 - Self-Test
echo Testing on this PC. Requires 600 MiB free in TEMP.
"runtime\python.exe" -B -u run_tests.py 
set "testresult=%errorlevel%"
if not "%testresult%"=="0" echo Some tests could not complete.
pause
exit /b %testresult%
