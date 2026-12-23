; Kich ban bo cai (Inno Setup). tools\build.py goi file nay sau khi da co dist\AudioLink

#define AppName "AudioLink"
#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
SourceDir=..
AppName={#AppName}
AppVersion={#AppVer}
AppPublisher=Long
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=Output
OutputBaseFilename=AudioLink-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=src\audiolink.ico
VersionInfoVersion={#AppVer}
UninstallDisplayIcon={app}\AudioLink.exe
PrivilegesRequiredOverridesAllowed=dialog
PrivilegesRequired=lowest
CloseApplications=no

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\AudioLink\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\AudioLink"; Filename: "{app}\AudioLink.exe"; AppUserModelID: "Long.AudioLink"
Name: "{autodesktop}\AudioLink"; Filename: "{app}\AudioLink.exe"; AppUserModelID: "Long.AudioLink"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AudioLink"; ValueData: """{app}\AudioLink.exe"" --autostart"; Flags: uninsdeletevalue; Tasks: autostart

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"
Name: "autostart"; Description: "Start with Windows"

[Run]
; Mo tuong lua UDP (chi chay khi cai quyen admin)
Filename: "{sys}\netsh.exe"; \
  Parameters: "advfirewall firewall add rule name=""AudioLink UDP"" dir=in action=allow protocol=UDP localport=50554,50555"; \
  Check: IsAdminInstallMode; Flags: runhidden
Filename: "{app}\AudioLink.exe"; Description: "Open AudioLink"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AudioLink UDP"""; \
  Check: IsAdminInstallMode; Flags: runhidden; RunOnceId: "DelAudioLinkFw"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var R: Integer;
begin
  if CurStep = ssInstall then
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM AudioLink.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var R: Integer;
begin
  if CurUninstallStep = usUninstall then
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM AudioLink.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
end;
