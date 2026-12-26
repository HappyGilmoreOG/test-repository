; Inno Setup script: packs dist\PlantMonitor\ (built by plantmon.spec) into one installer.
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=0.1.0 packaging\windows\installer.iss
; Output: dist\installer\PlantMonitor-Setup-<version>.exe
;
; What the installer does:
;   - installs the program to C:\Program Files\Plant Monitor
;   - creates C:\ProgramData\PlantMonitor\config and \data (settings and history; kept on uninstall)
;   - Start menu shortcut, optional desktop shortcut, optional "start when I sign in"
;   - optional Windows Firewall rule so other PCs can open the dashboards (ports 8080 and 8090)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; AppId identifies the app for upgrades and uninstall: never change it.
AppId={{6F1C2B7E-3D4A-4E59-9B1A-7A2C5D8E0F13}
AppName=Plant Monitor
AppVersion={#AppVersion}
AppVerName=Plant Monitor {#AppVersion}
AppPublisher=Plant Monitor
DefaultDirName={autopf}\Plant Monitor
DefaultGroupName=Plant Monitor
DisableProgramGroupPage=yes
OutputDir=..\..\dist\installer
OutputBaseFilename=PlantMonitor-Setup-{#AppVersion}
SetupIconFile=plantmon.ico
UninstallDisplayIcon={app}\PlantMonitor.exe
UninstallDisplayName=Plant Monitor
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Close a running Plant Monitor before upgrading it.
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Put a Plant Monitor shortcut on the desktop"
Name: "firewall"; Description: "Let other PCs on the network open the dashboards (Windows Firewall, ports 8080 and 8090)"
Name: "startup"; Description: "Start Plant Monitor automatically when I sign in to Windows"; Flags: unchecked

[Dirs]
; Settings and history live here so the program folder can stay read-only. Users may modify.
Name: "{commonappdata}\PlantMonitor"; Permissions: users-modify
Name: "{commonappdata}\PlantMonitor\config"; Permissions: users-modify
Name: "{commonappdata}\PlantMonitor\data"; Permissions: users-modify

[Files]
Source: "..\..\dist\PlantMonitor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Plant Monitor"; Filename: "{app}\PlantMonitor.exe"
Name: "{group}\Plant Monitor data folder"; Filename: "{commonappdata}\PlantMonitor"
Name: "{group}\Uninstall Plant Monitor"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Plant Monitor"; Filename: "{app}\PlantMonitor.exe"; Tasks: desktopicon
Name: "{userstartup}\Plant Monitor"; Filename: "{app}\PlantMonitor.exe"; Parameters: "--start --minimized"; Tasks: startup

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Plant Monitor"""; Flags: runhidden; Tasks: firewall
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Plant Monitor"" dir=in action=allow protocol=TCP localport=8080,8090"; Flags: runhidden; Tasks: firewall
Filename: "{app}\PlantMonitor.exe"; Description: "Open Plant Monitor now"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Plant Monitor"""; Flags: runhidden; RunOnceId: "RemoveFirewallRule"
