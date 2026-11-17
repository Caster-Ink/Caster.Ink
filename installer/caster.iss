; Caster.Ink setup program (Inno Setup 6). Built by installer\build.ps1, which passes:
;   /DAppVersion=0.1.0   /DStage=<dist\stage>   /DOut=<dist>
;
; What it does on the person's computer (decided 2026-11-16):
;   - installs for the current user, no administrator rights, into a folder they choose
;   - copies the staged files: python\, uv\, versions\<version>\, launch.pyw, install_packages.py, current.txt
;   - runs Microsoft's Visual C++ runtime installer, only when that runtime is missing (that step asks for
;     administrator rights)
;   - downloads the Python packages into env\ with uv (install_packages.py), showing the latest log line
;   - Start menu shortcut, optional desktop shortcut
; The models are downloaded later, by Caster.Ink's own first-run screen.
; Uninstall removes what setup put there (and env\, uv-cache\). It leaves library\, models\, logs\, runtime\ and
; the settings in %APPDATA%\Caster.Ink.

#ifndef AppVersion
  #error Pass /DAppVersion, /DStage and /DOut (installer\build.ps1 does)
#endif

[Setup]
AppId={{6E1B6C0E-2C0B-4F5E-9B7D-CA57E21C0DE5}
AppName=Caster.Ink
AppVersion={#AppVersion}
AppPublisher=Caster.Ink
AppPublisherURL=https://caster.ink
DefaultDirName={localappdata}\Programs\Caster.Ink
UsePreviousAppDir=yes
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile={#Stage}\versions\{#AppVersion}\branding\logo\caster.ico
UninstallDisplayIcon={app}\versions\{#AppVersion}\branding\logo\caster.ico
UninstallDisplayName=Caster.Ink
OutputDir={#Out}
OutputBaseFilename=CasterInk-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
; Shown on the folder page: the packages (about 5 GB installed, with uv's cache) and the models (about 20 GB)
; land in this folder too, unless another models folder is chosen later.
ExtraDiskSpaceRequired=26843545600

[Messages]
SelectDirLabel3=Setup will install Caster.Ink into the following folder. The Python packages (about 5 GB) and, later, the models (about 20 GB) and your library go into this folder too.

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Excludes: "\redist"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#Stage}\redist\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{autoprograms}\Caster.Ink"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launch.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\versions\{#AppVersion}\branding\logo\caster.ico"; AppUserModelID: "Caster.Ink"
Name: "{autodesktop}\Caster.Ink"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launch.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\versions\{#AppVersion}\branding\logo\caster.ico"; AppUserModelID: "Caster.Ink"; Tasks: desktopicon

[Run]
; shellexec: the runtime installer asks for administrator rights itself (a Windows prompt appears)
Filename: "{tmp}\vc_redist.x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Installing the Microsoft Visual C++ runtime (Windows asks for permission)..."; Flags: shellexec waituntilterminated; Check: VCRuntimeMissing
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launch.pyw"""; WorkingDir: "{app}"; Description: "Start Caster.Ink"; Flags: postinstall nowait skipifsilent; Check: PackagesInstalled

[UninstallDelete]
; made after setup copied its files, so setup doesn't know them: the packages, uv's cache, Python's caches
Type: filesandordirs; Name: "{app}\env"
Type: filesandordirs; Name: "{app}\uv-cache"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\versions"

[Code]
var
  PackagesOk: Boolean;

function VCRuntimeMissing: Boolean;
var
  Installed: Cardinal;
begin
  Result := not (RegQueryDWordValue(HKLM64, 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64', 'Installed', Installed)
                 and (Installed = 1));
end;

function WebView2Missing: Boolean;
var
  Version: String;
begin
  Result := not (
    (RegQueryStringValue(HKLM32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'))
    or
    (RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0')));
end;

function PackagesInstalled: Boolean;
begin
  Result := PackagesOk;
end;

{ Runs install_packages.py with the private Python and shows the latest line of its log until it has written
  env\.complete (done) or logs\install-failed.txt (failed). }
procedure InstallPackages;
var
  Page: TOutputProgressWizardPage;
  App, StatusFile, DoneFile, FailedFile: String;
  Line: AnsiString;
  ResultCode, Waited: Integer;
begin
  PackagesOk := False;
  App := ExpandConstant('{app}');
  StatusFile := App + '\logs\install-status.txt';
  DoneFile := App + '\env\.complete';
  FailedFile := App + '\logs\install-failed.txt';
  DeleteFile(StatusFile);
  DeleteFile(DoneFile);
  DeleteFile(FailedFile);
  Page := CreateOutputProgressPage('Downloading the Python packages',
    'About 3.2 GB. How long it takes depends on your internet connection.');
  Page.SetText('Starting...', '');
  Page.Show;
  try
    Page.ProgressBar.Style := npbstMarquee;
    if not Exec(App + '\python\python.exe', '"' + App + '\install_packages.py" "' + App + '"', App, SW_HIDE, ewNoWait, ResultCode) then
      Exit;
    Waited := 0;
    while True do
    begin
      Sleep(400);
      if FileExists(FailedFile) then
        Exit;
      if FileExists(DoneFile) then
      begin
        PackagesOk := True;
        Exit;
      end;
      if LoadStringFromFile(StatusFile, Line) then
        Page.SetText('Installing the Python packages...', String(Line))
      else
      begin
        Waited := Waited + 1;
        if (Waited > 150) and not FileExists(StatusFile) then  { a minute without a first line: it never started }
          Exit;
      end;
    end;
  finally
    Page.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    InstallPackages;
    if not PackagesOk then
      MsgBox('The Python packages could not be installed completely.' + #13#10 + #13#10 +
             'Caster.Ink''s files are in place. Check the internet connection, then run this setup program again: it continues where it stopped.' + #13#10 + #13#10 +
             'Details: ' + ExpandConstant('{app}\logs\install.log'), mbError, MB_OK);
    if WebView2Missing then
      MsgBox('Caster.Ink''s window needs the Microsoft Edge WebView2 Runtime, which was not found on this computer.' + #13#10 + #13#10 +
             'Install it from https://developer.microsoft.com/microsoft-edge/webview2/ before starting Caster.Ink.', mbInformation, MB_OK);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    MsgBox('Caster.Ink was removed.' + #13#10 + #13#10 +
           'Still on this computer, because they are yours:' + #13#10 +
           '  ' + ExpandConstant('{app}') + '  (library, models, logs)' + #13#10 +
           '  ' + ExpandConstant('{userappdata}\Caster.Ink') + '  (settings)' + #13#10 + #13#10 +
           'Delete those folders yourself if you no longer want them.', mbInformation, MB_OK);
end;
