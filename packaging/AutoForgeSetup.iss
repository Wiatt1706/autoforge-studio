; AutoForge Studio — Inno Setup 6 Windows Installer Script
; Installs cleanly into Program Files while keeping user data safe in %APPDATA%\AutoForgeStudio\data
; Supports silent/interactive in-place upgrade without losing workflows, data pools, or vault secrets!

#ifndef MyAppVersion
  #define MyAppVersion "2.2.0"
#endif

#define MyAppName "AutoForge Studio"
#define MyAppPublisher "AutoForge Studio"
#define MyAppURL "https://github.com/Wiatt1706/autoforge-studio"
#define MyAppExeName "AutoForgeStudio.exe"

[Setup]
AppId={{8D7E4A6F-2C1B-49A1-9E3D-4F8B1C6A2E90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={autopf}\AutoForge Studio
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist-release
OutputBaseFilename=AutoForge-Studio-Setup-{#MyAppVersion}
SetupIconFile=autoforge.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
CloseApplicationsFilter=AutoForgeStudio.exe
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut (创建桌面快捷方式)"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start silently in Windows system tray on login (开机托盘静默自启)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\AutoForgeStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{#MyAppName} (Admin / 向日葵远程支持)"; Filename: "{app}\{#MyAppExeName}"; Comment: "Right-click -> Run as administrator for Sunlogin/ToDesk control"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AutoForgeStudio"; ValueData: """{app}\{#MyAppExeName}"" --no-browser"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now (立即启动 AutoForge Studio)"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#MyAppExeName}"; Flags: nowait skipifnotsilent
