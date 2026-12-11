@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto dependencies
py -3 -m venv ".venv" 2>nul
if not errorlevel 1 goto dependencies
python -m venv ".venv"
if errorlevel 1 goto failed
:dependencies
".venv\Scripts\python.exe" -m pip install -r "requirements.txt"
if errorlevel 1 goto failed
echo Setup complete. Double-click start.bat to run.
pause
exit /b 0
:failed
echo Setup failed. Install Python 3.13 x64 with pip, then run this file again.
pause
exit /b 1
