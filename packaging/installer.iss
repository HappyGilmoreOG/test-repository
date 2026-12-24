; Inno Setup script for the Logix PID Autotuner installer.
; Built by packaging\build_windows.ps1, which passes /DAppVersion=x.y.z.
;
; - Installs for the current user (no admin rights needed); an administrator
;   can choose "install for all users" instead.
; - Includes its own copy of Python and all libraries; nothing else to install.
; - Installing a newer version over an older one upgrades it in place;
;   saved loop setups (in %USERPROFILE%\.logix_autotuner) are kept.

#define AppName "Logix PID Autotuner"
#define AppExe "Logix PID Autotuner.exe"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; AppId identifies the program for upgrades/uninstall - never change it.
AppId={{8C1B5E2A-4F7D-4B6E-9A3C-2D5F1E7A9B40}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=LogixPIDAutotuner-Setup-{#AppVersion}
SetupIconFile=..\pid_autotuner\gui\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; remove the previous version's libraries so nothing stale is left behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; normal install: "Launch" checkbox on the last page
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; silent install (in-app update): start the new version straight away
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent
