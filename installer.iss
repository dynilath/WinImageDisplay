#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z to ISCC
#endif

[Setup]
AppId=dynilath.WinImageDisplay
AppName=WinImageDisplay
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
AppPublisher=dynilath
AppPublisherURL=https://github.com/dynilath/WinImageDisplay
DefaultDirName={localappdata}\Programs\WinImageDisplay
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=dist
OutputBaseFilename=ImageDisplay-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=resources\icon.ico
UninstallDisplayIcon={app}\ImageDisplay.exe

[Files]
Source: "dist\ImageDisplay.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\WinImageDisplay"; Filename: "{app}\ImageDisplay.exe"

[Run]
Filename: "{app}\ImageDisplay.exe"; Description: "Launch WinImageDisplay"; Flags: nowait postinstall skipifsilent
Filename: "{app}\ImageDisplay.exe"; Flags: nowait skipifnotsilent; Check: Updating

[Code]
function Updating: Boolean;
begin
  Result := ExpandConstant('{param:APPUPDATE|0}') = '1';
end;
