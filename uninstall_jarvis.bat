@echo off
rem Stops Jarvis from starting with Windows.
cd /d "%~dp0"
python -m app.desktop.autostart uninstall
pause
