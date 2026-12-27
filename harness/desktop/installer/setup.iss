; The setup file for Windows. scripts/installer.mjs gives the names, so that a test leaves the real ones alone.
;
; Everything is put into <folder>\new first. Only when it is complete, and nothing of the old version runs any
; more, "current" and "new" change places. So a broken update leaves the old version as it was, and the
; path of the program, which schedules and the entry for starting after sign-in hold, never changes.
;
;   /ENDWORK=1       end the app and its work without asking (for /VERYSILENT)
;   /RELAUNCH=<exe>  this is an update from the app: wait until it has ended, and start it again in any case

#ifndef Name
  #error Use scripts/installer.mjs
#endif
#define Exe Name + ".exe"

[Setup]
AppId={#Id}
AppName={#Name}
AppVersion={#Version}
AppPublisher=TheWorker
VersionInfoVersion={#Version}
DefaultDirName={autopf}\{#Name}
; For one user, into their own folder. It never asks for the rights of an administrator.
PrivilegesRequired=lowest
SetupArchitecture=x64
MinVersion=10.0.17763
DisableProgramGroupPage=yes
DisableReadyPage=yes
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\current\{#Exe}
UninstallDisplayName={#Name}
OutputDir={#Out}
OutputBaseFilename={#Base}
Compression={#Pack}
SolidCompression=yes
WizardStyle=modern dynamic

[Messages]
WelcomeLabel2=This puts [name/ver] on your computer, for you only. It brings everything that it needs.%n%nYour tasks and settings are kept in a folder of their own.

[InstallDelete]
Type: filesandordirs; Name: "{app}\new"

[Files]
Source: "{#Source}\*"; DestDir: "{app}\new"; Flags: recursesubdirs createallsubdirs ignoreversion uninsneveruninstall

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\current\{#Exe}"; AppUserModelID: "{#Name}"

[Run]
Filename: "{app}\current\{#Exe}"; Description: "Open {#Name}"; Flags: postinstall nowait skipifsilent; Check: Swapped

[UninstallDelete]
Type: filesandordirs; Name: "{app}\current"
Type: filesandordirs; Name: "{app}\new"
Type: filesandordirs; Name: "{app}\previous"
Type: dirifempty; Name: "{app}"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  ApprovedKey = 'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run';
  WaitMs = 90000;

var
  IsSwapped: Boolean;

function Swapped: Boolean;
begin
  Result := IsSwapped;
end;

{ A program that runs cannot be opened for writing. So this sees it without changing anything. }
function Held(const FileName: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := False;
  if not FileExists(FileName) then
    Exit;
  try
    Stream := TFileStream.Create(FileName, fmOpenReadWrite or fmShareExclusive);
    Stream.Free;
  except
    Result := True;
  end;
end;

{ The app, or the harness that works on without its window. }
function Runs(const Folder: String): Boolean;
begin
  Result := Held(Folder + '\{#Exe}') or Held(Folder + '\resources\runtime\python.exe');
end;

function WaitForEnd(const Folder: String; const Most: Integer): Boolean;
var
  Waited: Integer;
begin
  Waited := 0;
  while Runs(Folder) and (Waited < Most) do begin
    Sleep(250);
    Waited := Waited + 250;
  end;
  Result := not Runs(Folder);
end;

{ The app ends its own work, so that what is cut off is tried again later. Nothing is killed from here. }
function EndWork(const Folder: String): Boolean;
var
  Code: Integer;
begin
  Log('asking the app to end');
  Exec(Folder + '\{#Exe}', '--end-for-setup --hidden', Folder, SW_HIDE, ewNoWait, Code);
  Result := WaitForEnd(Folder, WaitMs);
end;

function MayEnd(const Silent: Boolean; const What: String): Boolean;
begin
  if ExpandConstant('{param:ENDWORK|0}') = '1' then
    Result := True
  else if Silent then
    Result := False
  else
    Result := MsgBox('{#Name} is open, or works in the background.' + #13#10#13#10
      + 'It has to end before ' + What + '. Work that runs now is cut off. End it now?', mbConfirmation, MB_YESNO) = IDYES;
end;

const
  StillRuns = '{#Name} still runs, so nothing was changed. Open it, choose "Stop everything" in the settings, quit it, and try again.';

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Folder: String;
begin
  Result := '';
  Folder := ExpandConstant('{app}\current');
  if not Runs(Folder) then
    Exit;
  if ExpandConstant('{param:RELAUNCH|}') <> '' then begin
    { The app started this setup and ends by itself. }
    if not WaitForEnd(Folder, WaitMs) then
      Result := StillRuns;
  end else if not MayEnd(WizardSilent, 'the new version can take its place') then
    Result := StillRuns
  else if not EndWork(Folder) then
    Result := StillRuns;
end;

{ Renaming fails for a moment when a virus scanner looks at the new files. }
function Move(const FromName, ToName: String): Boolean;
var
  Tries: Integer;
begin
  Result := False;
  for Tries := 1 to 60 do begin
    Result := RenameFile(FromName, ToName);
    if Result then
      Exit;
    Sleep(500);
  end;
  Log('could not rename ' + FromName + ' to ' + ToName);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  App: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  App := ExpandConstant('{app}');
  DelTree(App + '\previous', True, True, True);
  if DirExists(App + '\current') and not Move(App + '\current', App + '\previous') then
    Log('the old version stays')
  else if Move(App + '\new', App + '\current') then
    IsSwapped := True
  else
    RenameFile(App + '\previous', App + '\current');
  if IsSwapped then
    DelTree(App + '\previous', True, True, True)
  else begin
    DelTree(App + '\new', True, True, True);
    SuppressibleMsgBox('The new version could not take the place of the old one. The old one is as it was. Restart the computer and try again.', mbError, MB_OK, IDOK);
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if not IsSwapped then
    Result := 20;
end;

{ Also after a failure: the person had the app open, and gets it back. }
procedure DeinitializeSetup;
var
  Again: String;
  Code: Integer;
begin
  Again := ExpandConstant('{param:RELAUNCH|}');
  if (Again <> '') and FileExists(Again) then
    Exec(Again, '', ExtractFileDir(Again), SW_SHOWNORMAL, ewNoWait, Code);
end;

function InitializeUninstall: Boolean;
var
  Folder: String;
begin
  Folder := ExpandConstant('{app}\current');
  Result := True;
  if not Runs(Folder) then
    Exit;
  Result := MayEnd(UninstallSilent, 'it can be removed') and EndWork(Folder);
  if not Result then
    SuppressibleMsgBox(StillRuns, mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep <> usPostUninstall then
    Exit;
  { The app writes these when the person switches on "Start after I sign in". }
  RegDeleteValue(HKCU, RunKey, '{#Name}');
  RegDeleteValue(HKCU, ApprovedKey, '{#Name}');
  Data := ExpandConstant('{userappdata}\{#Data}');
  Log('the data stays in ' + Data);
  if DirExists(Data) and not UninstallSilent then
    MsgBox('{#Name} is removed. Your tasks, settings and sign-ins to servers are still in' + #13#10#13#10 + Data
      + #13#10#13#10 + 'Delete this folder yourself if you do not want them any more.', mbInformation, MB_OK);
end;
