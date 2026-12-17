@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Mui review 4.0.14 - collect and cert check
chcp 65001 >nul
set "MUI_REVIEW_DIR=%~dp0"
echo Mui review: copies the installed app to TEMP and compares with folders 13 and 15. Read only. About 25 minutes.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; $d=$env:MUI_REVIEW_DIR; $root=[IO.Path]::GetFullPath([IO.Path]::Combine($d,'..\..\..')); $app=(-join [char[]](47336,48120,47924,51060)); $exe=[IO.Path]::Combine($root,'LUMI_16',$app,'runtime','python.exe'); if (-not [IO.File]::Exists($exe)) { [Console]::WriteLine('Cannot find runtime python under '+$root); exit 3 }; & $exe -B -X utf8 ([IO.Path]::Combine($d,'run_review414.py')) both 1500; exit $LASTEXITCODE"
echo.
echo Done. Results are in the result folder next to this file.
pause
