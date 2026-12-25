@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Execute primeiro setup_dev.bat & pause & exit /b 1)
.venv\Scripts\python -m savebridge discover %*
pause
