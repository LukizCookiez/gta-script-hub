#ifndef AppVersion
  #error AppVersion must be supplied by build_installer.ps1
#endif
#ifndef NumericVersion
  #define NumericVersion AppVersion
#endif
#ifndef AppExecutable
  #error AppExecutable must be supplied by build_installer.ps1
#endif
#ifndef WebView2Bootstrapper
  #error WebView2Bootstrapper must be supplied by build_installer.ps1
#endif
#ifndef ReleaseDirectory
  #define ReleaseDirectory "..\artifacts\release"
#endif

[Setup]
AppId={{B61FE2A7-5E41-4662-A260-A29B1AF565BA}
AppName=GTA Script Hub
AppVersion={#AppVersion}
AppPublisher=LukizCookiez
AppPublisherURL=https://github.com/LukizCookiez
AppSupportURL=https://github.com/LukizCookiez/gta-script-hub
VersionInfoVersion={#NumericVersion}
VersionInfoCompany=LukizCookiez
VersionInfoCopyright=Copyright (c) 2026 LukizCookiez
VersionInfoDescription=GTA Script Hub Setup
DefaultDirName={localappdata}\Programs\GTA Script Hub
DefaultGroupName=GTA Script Hub
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AppMutex=Local\GtaScriptHub.Desktop
SetupMutex=Local\GtaScriptHub.Setup
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\gta-script-hub.exe
OutputDir={#ReleaseDirectory}
OutputBaseFilename=GTA-Script-Hub-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\assets\command-hub.ico
SetupLogging=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "{#AppExecutable}"; DestDir: "{app}"; DestName: "gta-script-hub.exe"; Flags: ignoreversion
Source: "{#WebView2Bootstrapper}"; DestName: "MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\GTA Script Hub"; Filename: "{app}\gta-script-hub.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\GTA Script Hub"; Filename: "{app}\gta-script-hub.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\gta-script-hub.exe"; Description: "Launch GTA Script Hub"; Flags: nowait postinstall skipifsilent

[Code]
const
  WebView2Key = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasRuntimeVersion(RootKey: Integer): Boolean;
var
  VersionText: String;
  Version: Int64;
begin
  Result := False;
  if RegQueryStringValue(RootKey, WebView2Key, 'pv', VersionText) then
    if StrToVersion(VersionText, Version) then
      Result := Version > 0;
end;

function WebView2Installed: Boolean;
begin
  Result := HasRuntimeVersion(HKCU32) or HasRuntimeVersion(HKLM32);
  if IsWin64 then
    Result := Result or HasRuntimeVersion(HKCU64) or HasRuntimeVersion(HKLM64);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
  PreviousStatus: String;
begin
  Result := '';
  if WebView2Installed then
  begin
    Log('Microsoft Edge WebView2 Runtime is already installed.');
    Exit;
  end;

  if WizardSilent then
  begin
    if ExpandConstant('{param:INSTALLWEBVIEW2|0}') <> '1' then
    begin
      Result := 'Microsoft Edge WebView2 Runtime is required. Install it from ' +
        'https://developer.microsoft.com/microsoft-edge/webview2/consumer/ ' +
        'or rerun setup with /INSTALLWEBVIEW2=1 to allow the Microsoft downloader.';
      Exit;
    end;
  end
  else if MsgBox('GTA Script Hub requires Microsoft Edge WebView2 Runtime.' + #13#10#13#10 +
    'Download and install it now using Microsoft''s installer? An internet connection is required.',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
  begin
    Result := 'WebView2 Runtime was not installed. Allow its installation or install it from ' +
      'https://developer.microsoft.com/microsoft-edge/webview2/consumer/ and run setup again.';
    Exit;
  end;

  PreviousStatus := WizardForm.StatusLabel.Caption;
  WizardForm.StatusLabel.Caption := 'Downloading and installing Microsoft Edge WebView2 Runtime...';
  try
    ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
    if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install',
      '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then
      Result := 'Microsoft WebView2 setup could not start (Windows error ' + IntToStr(ExitCode) + ').'
    else if (ExitCode <> 0) and (ExitCode <> 3010) then
      Result := 'Microsoft WebView2 setup failed (exit code ' + IntToStr(ExitCode) + ').'
    else if not WebView2Installed then
      Result := 'Microsoft WebView2 setup finished, but the Runtime could not be detected.'
    else
      NeedsRestart := ExitCode = 3010;
  finally
    WizardForm.StatusLabel.Caption := PreviousStatus;
  end;
  if Result <> '' then
    Result := Result + ' Check your internet connection and Windows installation policies, ' +
      'install WebView2 from https://developer.microsoft.com/microsoft-edge/webview2/consumer/ ' +
      'and run setup again. If Windows requests a restart, restart first.';
end;
