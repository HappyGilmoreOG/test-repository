# Puts a "Plant Monitor" shortcut on the desktop that opens the control panel window.
# Run from the project folder after installing (python -m venv .venv; .\.venv\Scripts\pip install .):
#   powershell -ExecutionPolicy Bypass -File .\deploy\windows\create-shortcut.ps1
$ErrorActionPreference = "Stop"
$project = (Resolve-Path "$PSScriptRoot\..\..").Path
$exe = Join-Path $project ".venv\Scripts\plantmon-gui.exe"
if (-not (Test-Path $exe)) { throw "Not found: $exe. Install first: python -m venv .venv; .\.venv\Scripts\pip install ." }
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Plant Monitor.lnk"))
$lnk.TargetPath = $exe
$lnk.WorkingDirectory = $project   # so config\ and data\ are found next to the project
$lnk.Description = "Start and stop Plant Monitor"
$lnk.Save()
Write-Host "Shortcut created on the desktop: Plant Monitor"
