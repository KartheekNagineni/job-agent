@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -m job_agent apply
echo.
pause
