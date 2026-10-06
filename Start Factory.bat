@echo off
rem Double-click to start (or resume) the factory and open the dashboard.
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  echo The factory isn't installed yet - double-click "Install.bat" first.
  pause & exit /b 1
)
".venv\Scripts\python.exe" scripts\factory.py resume
timeout /t 2 >nul
start "" http://127.0.0.1:8765
echo Running. You can close this window - the factory keeps working in the background.
timeout /t 4 >nul
