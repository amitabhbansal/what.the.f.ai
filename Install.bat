@echo off
rem Double-click to install the factory on Windows 10/11 (safe to run again - it resumes).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
