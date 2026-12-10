@echo off
cd /d "%~dp0"
echo Rerunning only the assistant tests that failed or did not run last time...
".venv\Scripts\python.exe" run_evals.py --failed
pause
