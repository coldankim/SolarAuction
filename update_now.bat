@echo off
rem Update now: get merged code from GitHub, deploy to server if needed (double-click)
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
where python >nul 2>nul
if %errorlevel%==0 (python auto_update.py --now) else (py auto_update.py --now)
echo.
pause
