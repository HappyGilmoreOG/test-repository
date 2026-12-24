# Builds the Windows installer:  dist\LogixPIDAutotuner-Setup-<version>.exe
#
# Normally GitHub Actions runs this (see .github/workflows/build-installer.yml).
# To build on your own Windows PC instead: install Python 3.12 and Inno Setup 6,
# then in PowerShell, from the project folder, run:
#     powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$version = (python -c "import pid_autotuner; print(pid_autotuner.__version__)").Trim()
Write-Host "Building Logix PID Autotuner $version"

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

# 1. Bundle Python + all libraries + the app into dist\Logix PID Autotuner\
python -m PyInstaller --noconfirm --clean --windowed `
    --name "Logix PID Autotuner" `
    --icon "pid_autotuner\gui\icon.ico" `
    --add-data "pid_autotuner\gui\icon.png;pid_autotuner\gui" `
    --add-data "pid_autotuner\gui\icon.ico;pid_autotuner\gui" `
    --collect-submodules pyqtgraph `
    --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide2 `
    --exclude-module tkinter --exclude-module matplotlib --exclude-module pytest `
    "packaging\run_autotuner.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# 2. Check the bundled program actually starts (off-screen, against the simulator)
$env:QT_QPA_PLATFORM = "offscreen"
$p = Start-Process -FilePath "dist\Logix PID Autotuner\Logix PID Autotuner.exe" `
    -ArgumentList "--selftest" -Wait -PassThru
Remove-Item Env:\QT_QPA_PLATFORM
if ($p.ExitCode -ne 0) {
    Get-Content "$env:USERPROFILE\autotuner_selftest.log" -ErrorAction SilentlyContinue
    throw "Self-test of the bundled program failed (exit code $($p.ExitCode))"
}
Write-Host "Self-test passed"

# 3. Wrap it in a Setup.exe
$iscc = Get-Command iscc.exe -ErrorAction SilentlyContinue
if ($iscc) { $iscc = $iscc.Source }
else { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $iscc)) { throw "Inno Setup 6 not found - install it from jrsoftware.org" }
& $iscc "/DAppVersion=$version" "packaging\installer.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }

Get-ChildItem dist\*.exe | ForEach-Object { Write-Host "Built $($_.FullName)" }
