@echo off
REM One-time setup for the TradotX Firm on Windows. Double-click this file.
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.11 or newer from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup, then run this file again.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv || goto :fail
)

echo Installing packages...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install "alpaca-py>=0.27" "pandas>=2.2" numpy "python-dotenv>=1.0" pytest || goto :fail

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo.
    echo Created .env - open it in Notepad and paste your NEW Alpaca paper keys.
    notepad ".env"
)

echo.
echo Running tests...
".venv\Scripts\python.exe" -m pytest tests\test_firm.py -q || goto :fail

echo.
echo Setup complete. Double-click start_firm.bat to run the firm (dry run: no orders).
pause
exit /b 0

:fail
echo.
echo Setup failed - copy the messages above and send them to Claude.
pause
exit /b 1
