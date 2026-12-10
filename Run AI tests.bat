@echo off
cd /d "%~dp0"
echo Testing the chat assistant with about 30 questions. Takes a few minutes.
".venv\Scripts\python.exe" run_evals.py
pause
