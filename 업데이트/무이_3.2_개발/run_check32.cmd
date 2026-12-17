@echo off
chcp 65001 >nul
set "W=%~dp0"
"%W%..\LUMI_16\루미무이\runtime\python.exe" -B -X utf8 "%W%시험\windows_check32.py" %*
