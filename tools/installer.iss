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
; App tu cap nhat (updater.py): cai im lang xong thi mo lai
Filename: "{app}\AudioLink.exe"; Parameters: "{code:RelaunchArgs}"; Flags: nowait runasoriginaluser; Check: IsSelfUpdate

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AudioLink UDP"""; \
  Check: IsAdminInstallMode; Flags: runhidden; RunOnceId: "DelAudioLinkFw"

[Code]
function IsSelfUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:relaunch|0}') <> '0');
end;

function RelaunchArgs(Param: String): String;
begin
  if ExpandConstant('{param:relaunch|0}') = '2' then Result := '--tray' else Result := '';
end;

{ Cai "cho moi nguoi" va cai "rieng toi" nam o hai thu muc. Con sot ban kia thi no van tu mo cung Windows va giu cho cua ban moi,
  nen phai go no di. Cau hinh va may da ghep nam o %LOCALAPPDATA%\AudioLink nen khong mat. }
procedure RemoveOtherCopy;
var Root, R, I: Integer; Exe, Auto: String; HadAuto: Boolean;
begin
  if IsAdminInstallMode then Root := HKCU else Root := HKLM;
  if not RegQueryStringValue(Root, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppName}_is1', 'UninstallString', Exe) then
    if IsAdminInstallMode or not RegQueryStringValue(HKLM64, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppName}_is1', 'UninstallString', Exe) then
      Exit;
  Exe := RemoveQuotes(Exe);
  if not FileExists(Exe) then Exit;
  HadAuto := RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#AppName}', Auto);
  Log('Removing the other copy: ' + Exe);
  ShellExec('', Exe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, R);
  for I := 1 to 40 do begin
    if not FileExists(Exe) then Break;
    Sleep(500);
  end;
  { trinh go cu xoa luon muc mo cung Windows }
  if HadAuto then
    RegWriteStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#AppName}', ExpandConstant('"{app}\AudioLink.exe" --autostart'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var R: Integer;
begin
  if CurStep = ssInstall then begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM AudioLink.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
    Sleep(800);
    RemoveOtherCopy;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var R: Integer;
begin
  if CurUninstallStep = usUninstall then begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM AudioLink.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'AudioLink');
  end;
end;
