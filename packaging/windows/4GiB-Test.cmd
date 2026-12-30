@echo off
setlocal
cd /d "%~dp0"
title NEXUS 1.4.2 Direct Beta - 4GiB-Test
echo Testing on this PC. Requires 9 GiB free in TEMP.
"runtime\python.exe" -B -u run_tests.py --4g
set "testresult=%errorlevel%"
if not "%testresult%"=="0" echo Some tests could not complete.
pause
exit /b %testresult%
