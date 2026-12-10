@echo off
cd /d "%~dp0"
echo Making a clean copy of Quant AI for GitHub (no key, no private files)...
".venv\Scripts\python.exe" prepare_github.py
pause
