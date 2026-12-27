@echo off
setlocal
cd /d "%~dp0.."
call .venv\Scripts\activate.bat
pyinstaller --noconfirm --windowed --onefile --name SaveBridge ^
  --paths src src\savebridge\__main__.py
echo.
echo Executavel em dist\SaveBridge.exe
pause
