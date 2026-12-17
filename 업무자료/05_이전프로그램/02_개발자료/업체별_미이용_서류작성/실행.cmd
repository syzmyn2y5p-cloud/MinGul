@echo off
setlocal
cd /d "%~dp0"
if not exist "runtime\python.exe" goto missing
if not exist "app\server.py" goto missing
"runtime\python.exe" -B -X utf8 "app\server.py"
if errorlevel 1 pause
exit /b
:missing
echo Extract the entire ZIP to a folder first, then run this launcher.
pause
