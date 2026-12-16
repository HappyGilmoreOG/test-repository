# Installs Plant Monitor as a Windows service on a plant server (no Docker needed).
# Run in an elevated PowerShell from the repository folder. Requires Python 3.10+ and NSSM (https://nssm.cc).
#   .\deploy\windows\install-plant.ps1 -InstallDir C:\PlantMonitor -AdminPassword "..."
param(
  [string]$InstallDir = "C:\PlantMonitor",
  [Parameter(Mandatory = $true)][string]$AdminPassword,
  [int]$Port = 8080
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path "$InstallDir\config", "$InstallDir\data" | Out-Null
python -m venv "$InstallDir\venv"
& "$InstallDir\venv\Scripts\pip.exe" install --upgrade pip
& "$InstallDir\venv\Scripts\pip.exe" install .
if (-not (Test-Path "$InstallDir\config\plant.yaml")) {
  Copy-Item "config\plant.example.yaml" "$InstallDir\config\plant.yaml"
  Write-Host "Edit $InstallDir\config\plant.yaml before starting the service." -ForegroundColor Yellow
}
nssm install PlantMonitor "$InstallDir\venv\Scripts\plantmon.exe" "plant --config `"$InstallDir\config\plant.yaml`" --db `"$InstallDir\data\plant.db`" --port $Port"
nssm set PlantMonitor AppDirectory $InstallDir
nssm set PlantMonitor AppEnvironmentExtra "PLANTMON_ADMIN_PASSWORD=$AdminPassword"
nssm set PlantMonitor AppStdout "$InstallDir\data\service.log"
nssm set PlantMonitor AppStderr "$InstallDir\data\service.log"
nssm set PlantMonitor Start SERVICE_AUTO_START
New-NetFirewallRule -DisplayName "Plant Monitor" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow | Out-Null
Write-Host "Installed. Start with:  nssm start PlantMonitor   then open http://localhost:$Port"
