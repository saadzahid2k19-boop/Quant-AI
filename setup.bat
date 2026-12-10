@echo off
cd /d "%~dp0"
echo Setting up Quant AI...
echo.

where py >nul 2>nul
if %errorlevel%==0 (set PY=py) else (set PY=python)

if not exist ".venv\Scripts\python.exe" (
    echo Creating a private Python environment in .venv
    %PY% -m venv .venv
    if errorlevel 1 (
        echo Could not create it. Is Python installed from python.org?
        pause
        exit /b 1
    )
)

echo Installing the packages
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Installing failed. Check your internet connection and run setup.bat again.
    pause
    exit /b 1
)

echo.
echo Making the sample business
".venv\Scripts\python.exe" make_sample_business.py

echo.
echo Done. Next: double-click "Get receipts.bat", then "Start Quant AI.bat".
pause
