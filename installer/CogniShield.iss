; Inno Setup script: builds CogniShield-Setup-<version>.exe
; Compile with build_installer.bat (needs Inno Setup 6.3 or newer: https://jrsoftware.org/isdl.php)

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "CogniShield"
#define MyAppPublisher "CogniShield Team"
#define MyAppExeName "CogniShield.exe"

[Setup]
AppId={{8F4E2C1A-6B7D-4E3A-9C5F-1D2A3B4C5D6E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=Output
OutputBaseFilename=Setup
SetupIconFile=..\assets\cognishield.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
LicenseFile=license.txt
InfoBeforeFile=before_install.txt
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
WizardResizable=yes
DisableProgramGroupPage=no
WizardSizePercent=110
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\CogniShield\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\drivers\AR9271\*"; DestDir: "{app}\drivers\AR9271"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "install_rtlsdr_driver.bat"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "RTL-SDR_driver_guide.txt"; DestDir: "{app}\tools"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\RTL-SDR USB driver setup"; Filename: "{app}\tools\install_rtlsdr_driver.bat"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\tools\install_rtlsdr_driver.bat"; Description: "Set up the RTL-SDR USB driver (opens a short guide)"; Flags: shellexec postinstall skipifsilent unchecked

[Code]
// After the files are copied, run the program's built-in self-check so a broken
// installation is noticed immediately instead of at first launch.
procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := 'Checking the installation...';
    if (not Exec(ExpandConstant('{app}\{#MyAppExeName}'), '--selftest', '', SW_HIDE,
                 ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      SuppressibleMsgBox(
        'CogniShield was installed, but its self-check reported a problem.' + #13#10 +
        'Details: %LOCALAPPDATA%\CogniShield\selftest.txt and logs\cognishield.log',
        mbInformation, MB_OK, IDOK);
  end;
end;

// Uninstall: offer to remove the saved database and logs as well.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\CogniShield');
    if DirExists(DataDir) then
      if MsgBox('Also delete your saved CogniShield data (alert history, database, logs)?',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
