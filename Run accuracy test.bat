@echo off
cd /d "%~dp0"
echo Measuring how accurately Quant reads documents. About 15 minutes the first time.
".venv\Scripts\python.exe" run_accuracy.py
pause
