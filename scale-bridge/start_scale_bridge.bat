@echo off
REM Starts the scale bridge for Bottle Fill Checks. Leave this window open while weighing.
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
%PY% scale_bridge.py %*
echo.
echo The bridge has stopped. If Python is not installed, get it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during install.
pause
