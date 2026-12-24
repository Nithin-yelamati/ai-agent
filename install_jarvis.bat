@echo off
rem One-time setup: installs what Jarvis needs, asks for the keys, and makes Jarvis start with Windows.
rem Double-click this file. Run it again any time: it keeps what is already done.
rem   install_jarvis.bat /dry   only shows what it would do (nothing is installed or changed)
setlocal
cd /d "%~dp0"
set "DRY="
if /i "%~1"=="/dry" set "DRY=1"
echo.
echo === Installing Jarvis (the first time takes a few minutes) ===
echo.

rem 1. Python 3.11 or newer: Jarvis's own one if it's there, else the Python launcher's newest, else python
set "BASE="
if exist ".venv\Scripts\python.exe" call :new_enough ".venv\Scripts\python.exe" && set "BASE=.venv\Scripts\python.exe"
for %%V in (3.13 3.12 3.11) do if not defined BASE call :new_enough py -%%V && set "BASE=py -%%V"
if not defined BASE call :new_enough python && set "BASE=python"
if not defined BASE goto need_python
echo [1/4] Python: %BASE%

rem 2. Jarvis's own Python environment (.venv in this folder), so nothing else on the laptop changes
if exist ".venv\Scripts\python.exe" (
  echo [2/4] Jarvis's Python environment: already there.
) else (
  echo [2/4] Making Jarvis's own Python environment...
  call :run %BASE% -m venv .venv || goto failed
)
set "PY=.venv\Scripts\python.exe"
if defined DRY if not exist "%PY%" set "PY=%BASE%"

rem 3. What Jarvis needs
echo [3/4] Installing what Jarvis needs...
call :run "%PY%" -m pip install --disable-pip-version-check -q -r requirements-desktop.txt || goto failed

rem 4. The keys, then start with Windows
echo [4/4] Your keys (press Enter to skip one, or to keep the one already set):
call :run "%PY%" -m app.desktop.setup
echo.
call :run "%PY%" -m app.desktop.autostart install || goto failed
echo.
echo Done. Jarvis now starts by itself when you log in.
echo Look for the round icon near the clock, then say "Hey Jarvis".
echo Right-click the icon and choose "Open Jarvis" for its window.
echo To check your keys later: "%PY%" -m app.desktop.setup --check
echo.
if not defined DRY pause
exit /b 0

:need_python
echo Jarvis needs Python 3.11 or newer, and it isn't installed.
if defined DRY ( echo [would offer] winget install -e --id Python.Python.3.12 & exit /b 0 )
choice /m "Install Python 3.12 now with winget"
if errorlevel 2 goto no_python
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements || goto no_python
echo Python is installed. Close this window and double-click install_jarvis.bat again.
pause
exit /b 0

:no_python
echo.
echo Install Python 3.11 or newer from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo then double-click install_jarvis.bat again.
pause
exit /b 1

:failed
echo.
echo Something went wrong. Take a screenshot of this window; docs\USER_GUIDE.md has the usual fixes.
if not defined DRY pause
exit /b 1

rem ---- helpers ----
:new_enough
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
exit /b %errorlevel%

:run
if defined DRY ( echo   [would run] %* & exit /b 0 )
%*
exit /b %errorlevel%
