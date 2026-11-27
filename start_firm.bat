@echo off
REM Starts the TradotX Firm. Dry run (no orders) unless TRADOTX_FIRM_LIVE_TRADING=true is in .env
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run install_firm.bat first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" run_firm.py
pause
