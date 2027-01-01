@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  python -I -B installer\setup.py %*
) else (
  py -3 -I -B installer\setup.py %*
)
set result=%errorlevel%
if not "%result%"=="0" pause
exit /b %result%
