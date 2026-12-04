; Optional Inno Setup 6 script for YT Batch Studio (Windows x64)
; Used when `iscc.exe` is available in CI/release environments.
[Setup]
AppId={{8D62C374-2C9E-464B-994F-70A21B97B8D1}
AppName=YT Batch Studio
AppVersion=1.0.2
AppVerName=YT Batch Studio 1.0.2
AppPublisher=YT Batch Studio
DefaultDirName={localappdata}\Programs\YTBatchStudio
DefaultGroupName=YT Batch Studio
PrivilegesRequired=lowest
OutputDir=..\..\dist\windows
OutputBaseFilename=YTBatchStudio-1.0.2-win64-inno-UNSIGNED
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\YTBatchStudio.exe

[Files]
Source: "..\..\dist\windows\YTBatchStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\YT Batch Studio"; Filename: "{app}\YTBatchStudio.exe"
Name: "{group}\Uninstall YT Batch Studio"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\YTBatchStudio.exe"; Description: "Launch YT Batch Studio"; Flags: nowait postinstall skipifsilent
