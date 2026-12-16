@echo off
REM Pretend scale for testing without a real scale. In the page use IP 127.0.0.1, port 4001.
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
%PY% scale_simulator.py %*
pause
