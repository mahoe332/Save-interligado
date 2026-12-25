@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Execute primeiro setup_dev.bat & pause & exit /b 1)
.venv\Scripts\python -m pytest -q || goto :error
.venv\Scripts\python -m PyInstaller --noconfirm --clean --onefile --windowed --name SaveBridge --paths . scripts\entry.py || goto :error
echo Criado: dist\SaveBridge.exe
exit /b 0
:error
exit /b 1
