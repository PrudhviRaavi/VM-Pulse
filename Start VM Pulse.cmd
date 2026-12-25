@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Creating the VM Pulse virtual environment...
    py -3 -m venv .venv || goto setup_error
)
".venv\Scripts\python.exe" -c "import flask, psutil, reportlab" >nul 2>&1
if errorlevel 1 (
    echo Installing requirements for first use...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto setup_error
)
".venv\Scripts\python.exe" launch.py
if errorlevel 1 pause
exit /b
:setup_error
echo Check that Python 3.10+ and the Python launcher are installed and that pip can reach the package index.
pause
exit /b 1
