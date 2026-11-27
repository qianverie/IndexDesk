@echo off
set "PYTHONDONTWRITEBYTECODE=1"
where pyw.exe >nul 2>nul
if errorlevel 1 goto console
start "" pyw.exe -3 "%~dp0main.py" %*
exit /b
:console
python "%~dp0main.py" %*
if errorlevel 1 pause
