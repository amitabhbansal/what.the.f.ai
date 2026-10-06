@echo off
rem Double-click to pause the factory (the reel in progress continues later from where it stopped).
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" scripts\factory.py stop
echo Paused. Double-click "Start Factory.bat" to continue.
timeout /t 4 >nul
