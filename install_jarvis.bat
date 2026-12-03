@echo off
rem One-time setup: installs what Jarvis needs and makes it start with Windows.
rem Double-click this file. Your keys must already be in .env (in this folder).
cd /d "%~dp0"
echo.
echo === Installing Jarvis (this can take a few minutes the first time) ===
echo.
python -m pip install -r requirements-desktop.txt
if errorlevel 1 goto failed
echo.
python -m app.desktop.autostart install
if errorlevel 1 goto failed
echo.
echo Done. Jarvis now starts by itself when you log in.
echo Look for the round icon near the clock, then say "hey Jarvis".
echo.
pause
exit /b 0
:failed
echo.
echo Something went wrong. Take a screenshot of this window and send it to Nithin.
pause
exit /b 1
