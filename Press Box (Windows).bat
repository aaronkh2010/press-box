@echo off
rem Run Press Box from source on Windows (the downloadable app doesn't need this).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up Python packages ^(one time^) ...
  py -3 -m venv .venv || python -m venv .venv || (echo Python 3.9+ is needed: https://www.python.org/downloads/ & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || (echo Setup failed. & pause & exit /b 1)
)
start "" ".venv\Scripts\pythonw.exe" -X utf8 -m pressbox app
