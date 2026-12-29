; Windows installer. Built by .github/workflows/build-plantscan.yml.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{7C0B4E52-93A1-4D0E-8B6F-2E1D5A7F9C34}
AppName=Plant Network Scanner
AppVersion={#Version}
AppPublisher=Plant Network Scanner
DefaultDirName={autopf}\Plant Network Scanner
; Just for the current user, so no administrator rights are needed.
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\plantscan\data\icon.ico
UninstallDisplayIcon={app}\PlantNetworkScanner.exe
OutputDir=..\dist
OutputBaseFilename=PlantNetworkScanner-Setup-{#Version}
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Add a desktop icon"

[InstallDelete]
; Clear the previous version's libraries when updating.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\PlantNetworkScanner\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Plant Network Scanner"; Filename: "{app}\PlantNetworkScanner.exe"
Name: "{autodesktop}\Plant Network Scanner"; Filename: "{app}\PlantNetworkScanner.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PlantNetworkScanner.exe"; Description: "Start Plant Network Scanner"; Flags: nowait postinstall skipifsilent
; After an update started from the app's own button, open the app again.
Filename: "{app}\PlantNetworkScanner.exe"; Flags: nowait; Check: StartedByUpdateButton

[Code]
function StartedByUpdateButton: Boolean;
begin
  Result := ExpandConstant('{param:update|0}') = '1';
end;
