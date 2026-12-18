; Change the version here for each release.
#define AppVer "0.2"

[Setup]
AppId=TradeDangerousBetterGUI
AppName=Trade Dangerous Better GUI
AppVersion={#AppVer}
AppPublisher=Trade Dangerous Dev Team, Mohammed Alemam
DefaultDirName={autopf}\TradeDangerousBetterGUI
DefaultGroupName=Trade Dangerous Better GUI
OutputBaseFilename=TradeDangerousBetterGUI-Setup-{#AppVer}
SetupIconFile=tradedangerouscrest.ico
UninstallDisplayIcon={app}\TradeDangerousBetterGUI.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked

[Files]
Source: "dist\TradeDangerousBetterGUI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Trade Dangerous Better GUI"; Filename: "{app}\TradeDangerousBetterGUI.exe"; WorkingDir: "{app}"
Name: "{commondesktop}\Trade Dangerous Better GUI"; Filename: "{app}\TradeDangerousBetterGUI.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKLM; Subkey: "Software\TradeDangerous"; ValueType: string; ValueName: "InstallChannel"; ValueData: "packaged"

[Code]
function GetUserDataDir(Param: String): String;
begin
  Result := ExpandConstant('{localappdata}\TradeDangerous');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
  Response: Integer;
begin
  if CurUninstallStep = usUninstall then begin
    DataDir := GetUserDataDir('');
    if DirExists(DataDir) then begin
      Response := SuppressibleMsgBox(
        'Do you also want to remove your Trade Dangerous Better GUI user data?' + #13#10 + #13#10 +
        DataDir,
        mbConfirmation,
        MB_YESNO,
        IDNO
      );
      if Response = IDYES then begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;