#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
[Setup]
AppId={{7B0E3A52-4C1F-4D7A-9B7E-5A1F0C0D0001}
AppName=Titan Musical
AppVersion={#AppVersion}
AppPublisher=J&G by Jorge
DefaultDirName={autopf}\Titan Musical
DefaultGroupName=Titan Musical
OutputDir=dist_installer
OutputBaseFilename=TitanMusical-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\TitanMusical.exe
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
WizardStyle=modern

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"; Flags: checkedonce

[Files]
Source: "dist\TitanMusical\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autodesktop}\Titan Musical"; Filename: "{app}\TitanMusical.exe"; Tasks: desktopicon
Name: "{group}\Titan Musical"; Filename: "{app}\TitanMusical.exe"

[Run]
; instalacion normal: pregunta si abrir
Filename: "{app}\TitanMusical.exe"; Description: "Abrir Titan Musical"; Flags: nowait postinstall skipifsilent
; actualizacion automatica (silenciosa): vuelve a abrir la app sola
Filename: "{app}\TitanMusical.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent
