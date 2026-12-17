@echo off
rem Puts a "PID Autotuner" shortcut on your desktop. Run it once.
setlocal
cd /d "%~dp0"
set "TARGET=%~dp0Launch Autotuner.bat"
set "ICON=%~dp0pid_autotuner\gui\icon.ico"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d=[Environment]::GetFolderPath('Desktop');" ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'PID Autotuner.lnk'));" ^
  "$s.TargetPath=$env:TARGET; $s.WorkingDirectory=(Get-Location).Path;" ^
  "$s.IconLocation=$env:ICON; $s.WindowStyle=7;" ^
  "$s.Description='Logix PID Autotuner'; $s.Save()"
if errorlevel 1 (
    echo Could not create the shortcut.
) else (
    echo A "PID Autotuner" shortcut has been added to your desktop.
)
echo.
pause
