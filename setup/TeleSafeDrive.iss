#define AppName "TeleSafeDrive Hybrid"
[Setup]
AppId=SunilSathipathi.TeleSafeDriveHybrid
AppName={#AppName}
AppVersion=0.2.1
AppPublisher=SunilSathipathi
AppPublisherURL=https://github.com/SunilSathipathi/telegram-drive-safe
DefaultDirName={localappdata}\Programs\TeleSafeDrive Hybrid
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=..\dist
OutputBaseFilename=TeleSafeDrive-Setup
UninstallDisplayIcon={app}\TeleSafeDriveHybrid.exe
Compression=lzma2/fast
WizardStyle=modern
DisableProgramGroupPage=yes
AppMutex=Local\TeleSafeDriveDesktop
CloseApplications=no

[Files]
Source: "..\dist\TeleSafeDriveHybrid.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\TeleSafeDriveHybrid.exe"
Name: "{group}\Getting started"; Filename: "https://github.com/SunilSathipathi/telegram-drive-safe#readme"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\TeleSafeDriveHybrid.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TeleSafeDriveHybrid.exe"; Description: "Open TeleSafeDrive Hybrid"; Flags: nowait postinstall skipifsilent

[Code]
function HasDriver: Boolean;
var
  Root: String;
begin
  Result := RegQueryStringValue(HKLM32, 'SOFTWARE\WinFsp', 'InstallDir', Root)
    and FileExists(AddBackslash(Root) + 'bin\winfsp-x64.dll');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  Manager: String;
begin
  Result := '';
  if HasDriver then exit;
  Result := 'Install WinFsp from https://winfsp.dev/rel/ and retry setup. A Windows administrator may need to approve the driver.';
  if WizardSilent then exit;
  Manager := ExpandConstant('{localappdata}\Microsoft\WindowsApps\winget.exe');
  if FileExists(Manager) and
     (MsgBox('TeleSafeDrive needs the WinFsp driver to mount a drive. Install it now using Windows Package Manager? Windows may ask for administrator approval.', mbConfirmation, MB_YESNO) = IDYES) then
  begin
    if Exec(Manager, 'install --id WinFsp.WinFsp --exact --source winget --interactive', '', SW_SHOW, ewWaitUntilTerminated, Code) then
      if HasDriver then Result := '';
  end;
  if Result <> '' then
    if MsgBox('Open the official WinFsp download page?', mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', 'https://winfsp.dev/rel/', '', '', SW_SHOW, ewNoWait, Code);
end;
