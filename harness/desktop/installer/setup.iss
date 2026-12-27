; The setup file for Windows. scripts/installer.mjs gives the names, so that a test leaves the real ones alone.
;
; Everything is put into <folder>\new first. Only when it is complete, and nothing of the old version runs any
; more, "current" and "new" change places. So a broken update leaves the old version as it was, and the
; path of the program, which schedules and the entry for starting after sign-in hold, never changes.
;
; Each of these folders has a file in it that says that this setup made it. Without that file a folder is
; never deleted or renamed, and a folder that holds something else is refused before anything is written.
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

[Files]
; First, so that also a part of a copy can be told from a folder of somebody else.
Source: "{#Mark}"; DestDir: "{app}\new"; DestName: "made-by-setup.txt"; Flags: ignoreversion uninsneveruninstall
Source: "{#Source}\*"; DestDir: "{app}\new"; Flags: recursesubdirs createallsubdirs ignoreversion uninsneveruninstall

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\current\{#Exe}"; AppUserModelID: "{#Name}"

[Run]
Filename: "{app}\current\{#Exe}"; Description: "Open {#Name}"; Flags: postinstall nowait skipifsilent; Check: Swapped

[UninstallDelete]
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

function Named(const Path: String): Boolean;
begin
  Result := FileExists(Path) or DirExists(Path);
end;

function Ours(const Folder: String): Boolean;
var
  Text: AnsiString;
begin
  Result := LoadStringFromFile(Folder + '\made-by-setup.txt', Text) and (Trim(String(Text)) = '{#Id}');
end;

{ The only way in which this setup deletes a folder. The file that says whose it is goes last, and only
  when all the rest is gone: a file in use can stay, and then the folder has to be known the next time. }
procedure Remove(const Folder: String);
var
  Found: TFindRec;
  Mark: AnsiString;
  Left: Boolean;
begin
  if not Ours(Folder) then begin
    if Named(Folder) then
      Log('not ours, so it stays: ' + Folder);
    Exit;
  end;
  Left := False;
  if FindFirst(Folder + '\*', Found) then
    try
      repeat
        if (Found.Name <> '.') and (Found.Name <> '..') and (CompareText(Found.Name, 'made-by-setup.txt') <> 0) then
          if not DelTree(Folder + '\' + Found.Name, Found.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0, True, True) then
            Left := True;
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
  if Left then begin
    Log('a part of it is in use, so it stays for the next time: ' + Folder);
    Exit;
  end;
  LoadStringFromFile(Folder + '\made-by-setup.txt', Mark);
  if not DelTree(Folder, True, True, True) and DirExists(Folder) then
    SaveStringToFile(Folder + '\made-by-setup.txt', Mark, False);
end;

{ An earlier start of this setup that did not get to its end leaves its uninstaller there. }
function InstalledHere(const App: String): Boolean;
var
  Where: String;
begin
  Result := RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#Id}_is1', 'Inno Setup: App Path', Where)
    and (CompareText(RemoveBackslashUnlessRoot(Where), RemoveBackslashUnlessRoot(App)) = 0);
end;

{ Why this folder cannot be used, or nothing. It is empty, or it is ours. }
function Refusal(const App: String): String;
var
  Names: TArrayOfString;
  Found: TFindRec;
  I: Integer;
  Known: Boolean;
begin
  Result := '';
  Known := False;
  Names := ['new', 'current', 'previous'];
  for I := 0 to 2 do
    if Ours(App + '\' + Names[I]) then
      Known := True
    else if Named(App + '\' + Names[I]) then begin
      Result := 'In ' + App + ' there is already something with the name "' + Names[I] + '" that this setup did not make. Nothing was changed. Choose an empty folder.';
      Exit;
    end;
  if Known or not DirExists(App) then
    Exit;
  if FindFirst(App + '\*', Found) then
    try
      repeat
        if (Found.Name <> '.') and (Found.Name <> '..') and not ((Pos('unins', Lowercase(Found.Name)) = 1) and InstalledHere(App)) then
          Result := 'The folder ' + App + ' is not empty, and {#Name} is not in it. Nothing was changed. Choose an empty folder.';
      until (Result <> '') or not FindNext(Found);
    finally
      FindClose(Found);
    end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Why: String;
begin
  Result := True;
  if (CurPageID <> wpSelectDir) or WizardSilent then
    Exit; { without a window PrepareToInstall says it }
  Why := Refusal(WizardDirValue);
  Result := Why = '';
  if not Result then
    MsgBox(Why, mbError, MB_OK);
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
  Result := Refusal(ExpandConstant('{app}'));
  if Result <> '' then
    Exit;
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
  App := ExpandConstant('{app}');
  if CurStep = ssInstall then
    Remove(App + '\new'); { of a setup that did not get to its end }
  if CurStep <> ssPostInstall then
    Exit;
  Remove(App + '\previous');
  if DirExists(App + '\current') and not Move(App + '\current', App + '\previous') then
    Log('the old version stays')
  else if Move(App + '\new', App + '\current') then
    IsSwapped := True
  else
    RenameFile(App + '\previous', App + '\current');
  if IsSwapped then
    Remove(App + '\previous')
  else begin
    Remove(App + '\new');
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
  if CurUninstallStep = usUninstall then begin
    Remove(ExpandConstant('{app}\current'));
    Remove(ExpandConstant('{app}\new'));
    Remove(ExpandConstant('{app}\previous'));
  end;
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
