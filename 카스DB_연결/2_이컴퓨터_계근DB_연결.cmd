@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0cas_connect.ps1"
if errorlevel 1 pause
