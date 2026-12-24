@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  py -3 -B -X utf8 app.py --open
) else (
  python -B -X utf8 app.py --open
)
if errorlevel 1 pause
