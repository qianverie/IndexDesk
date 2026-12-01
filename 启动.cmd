@echo off
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%~dp0.venv\Scripts\pythonw.exe" goto global
start "" "%~dp0.venv\Scripts\pythonw.exe" -B "%~dp0main.py" %*
exit /b
:global
where pyw.exe >nul 2>nul
if errorlevel 1 goto console
start "" pyw.exe -3 "%~dp0main.py" %*
exit /b
:console
python "%~dp0main.py" %*
if errorlevel 1 pause
