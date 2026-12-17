@echo off
rem Starts the Logix PID Autotuner. Double-click this file, or use the
rem desktop shortcut made by "Create Desktop Shortcut.bat".
setlocal
cd /d "%~dp0"

rem --- Find Python (the "py" launcher first, then "python") ---
set "PY="
set "PYW="
py --version >nul 2>nul && (set "PY=py" & set "PYW=pyw")
if not defined PY python --version >nul 2>nul && (set "PY=python" & set "PYW=pythonw")
if not defined PY (
    echo.
    echo  Python was not found on this PC.
    echo.
    echo  Install it from https://www.python.org/downloads/
    echo  and tick "Add python.exe to PATH" on the first installer screen.
    echo.
    pause
    exit /b 1
)

rem --- Install the required packages the first time ---
%PY% -c "import PySide6, pyqtgraph, pycomm3, scipy, numpy" >nul 2>nul
if errorlevel 1 (
    echo Installing required packages - this only happens once...
    %PY% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo  Package installation failed. See the messages above.
        pause
        exit /b 1
    )
)

rem --- Start the program without a console window ---
start "" %PYW% -m pid_autotuner
exit /b 0
