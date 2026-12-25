@echo off
cd /d "%~dp0"
py -3 -m venv .venv || goto :error
.venv\Scripts\python -m pip install -r requirements-dev.txt || goto :error
echo Ambiente pronto. Execute run.bat.
pause
exit /b 0
:error
echo Falhou. Precisa do Python 3.11 ou superior (x64).
pause
exit /b 1
