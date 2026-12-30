@echo off
setlocal
cd /d "%~dp0"
title NEXUS 1.4.2 Direct Beta - Large-Test
echo Testing on this PC. Requires 2.2 GiB free in TEMP.
"runtime\python.exe" -B -u run_tests.py --large
set "testresult=%errorlevel%"
if not "%testresult%"=="0" echo Some tests could not complete.
pause
exit /b %testresult%
