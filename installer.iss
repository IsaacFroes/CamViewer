; CamViewer installer (Inno Setup 6). Built by build.py, which passes AppVersion, SourceDir,
; OutputDir and IconFile. Installs for the current user only: no administrator password needed.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F3B2C1E-8A47-4D2B-9C55-CA3E1D7F0B21}
AppName=CamViewer
AppVersion={#AppVersion}
AppVerName=CamViewer {#AppVersion}
AppPublisher=CamViewer
DefaultDirName={localappdata}\Programs\CamViewer
DefaultGroupName=CamViewer
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename=CamViewer-{#AppVersion}-setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\CamViewer.exe
UninstallDisplayName=CamViewer
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; drop files from an older version so stale plugins are never loaded
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\CamViewer"; Filename: "{app}\CamViewer.exe"
Name: "{autodesktop}\CamViewer"; Filename: "{app}\CamViewer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CamViewer.exe"; Description: "{cm:LaunchProgram,CamViewer}"; Flags: nowait postinstall skipifsilent
