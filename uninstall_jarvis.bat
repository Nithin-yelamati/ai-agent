@echo off
rem Stops Jarvis from starting with Windows. Your notes, memory and keys stay (setup can remove the keys).
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -m app.desktop.autostart uninstall
pause
