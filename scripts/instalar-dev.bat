@echo off
setlocal
cd /d "%~dp0.."
py -3.11 -m venv .venv 2>nul || py -3 -m venv .venv || python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pip install -e .
echo.
echo Ambiente pronto. Rode scripts\executar.bat
pause
