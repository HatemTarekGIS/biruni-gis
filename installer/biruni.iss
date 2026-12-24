; Biruni GIS - Windows installer (Inno Setup 6)
; Built by scripts\build.ps1, which passes /DAppVersion=... /DStageDir=... /DOutDir=...

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef StageDir
  #define StageDir "..\dist\stage"
#endif
#ifndef OutDir
  #define OutDir "..\dist"
#endif
#define AppName "Biruni GIS"
#define AppExe "Biruni GIS.exe"

[Setup]
AppId={{6B1C2F57-9A4E-4D8B-B3E1-0F5A7C2D9E41}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Biruni GIS contributors
AppCopyright=Copyright (C) 2026 Biruni GIS contributors - GNU GPL v2 or later
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile={#StageDir}\LICENSE.txt
InfoBeforeFile={#StageDir}\NOTICE.txt
SetupIconFile={#StageDir}\app\plugins\biruni\resources\branding\biruni.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
OutputDir={#OutDir}
OutputBaseFilename=Biruni-GIS-{#AppVersion}-Setup
Compression=lzma2/ultra64
LZMADictionarySize=131072
LZMANumBlockThreads=4
LZMANumFastBytes=273
SolidCompression=yes
LZMAUseSeparateProcess=yes
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[CustomMessages]
english.PreparingEngine=Preparing the map engine (this takes a moment)...
arabic.PreparingEngine=جارٍ تجهيز محرك الخرائط (قد يستغرق ذلك لحظات)...
english.ProjectFile=QGIS project
arabic.ProjectFile=مشروع QGIS
; the privacy page (see [Code]): what the update check sends, and the choice to turn it off
english.PrivacyTitle=Privacy
arabic.PrivacyTitle=الخصوصية
english.PrivacyDesc=What Biruni GIS sends when it checks for updates
arabic.PrivacyDesc=ما يرسله بيروني عند البحث عن التحديثات
english.PrivacyText1=Biruni GIS can check by itself for a newer version when it starts and every few hours. This sends a request to biruni-gis.com that carries only the version numbers of Biruni GIS and of its map engine, and an anonymous mark once a day or once a month so that the copies in use can be counted.
arabic.PrivacyText1=يستطيع بيروني أن يبحث بنفسه عن إصدار أحدث عند بدء التشغيل وكل بضع ساعات. يُرسَل بذلك طلب إلى biruni-gis.com يحمل رقمَي إصدار بيروني ومحرك الخرائط فقط، وعلامة مجهولة مرة في اليوم أو مرة في الشهر ليُحصى عدد النسخ المستعملة.
english.PrivacyText2=No personal data, files, projects or location are sent, and no installation number. If you turn this off, nothing is sent until you choose Check for Updates yourself. You can change this at any time inside the program.
arabic.PrivacyText2=لا تُرسَل أي بيانات شخصية ولا ملفات ولا مشاريع ولا موقع جغرافي، ولا رقم تثبيت. وإن عطّلت هذا الخيار فلن يُرسَل شيء حتى تختار «البحث عن تحديثات» بنفسك. ويمكنك تغيير ذلك في أي وقت من داخل البرنامج.
english.PrivacyLink=Read the privacy policy
arabic.PrivacyLink=قراءة سياسة الخصوصية
english.PrivacyUrl=https://biruni-gis.com/privacy.html?lang=en
arabic.PrivacyUrl=https://biruni-gis.com/privacy.html?lang=ar
english.UpdateCheckBox=Check for updates automatically
arabic.UpdateCheckBox=البحث عن تحديثات تلقائيًا
english.MemoUpdateCheck=Automatic update check:
arabic.MemoUpdateCheck=البحث التلقائي عن تحديثات:
english.MemoOn=on
arabic.MemoOn=مفعَّل
english.MemoOff=off (nothing is sent until you check by hand)
arabic.MemoOff=متوقف (لا يُرسَل شيء حتى تبحث بنفسك)

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; over an older installation: takes the files this engine no longer carries out of the old one (see [Run]; always
; run, because no single folder tells every older engine apart)
Source: "..\scripts\trim_engine.py"; DestDir: "{tmp}"; Flags: deleteafterinstall

[InstallDelete]
; Biruni's own code is replaced whole: a tool that is no longer part of it must not stay from an older version
Type: filesandordirs; Name: "{app}\app\plugins\biruni"
; the engine's Pillow is a newer one (scripts/engine-packages.txt): nothing of the old one stays between its files
Type: filesandordirs; Name: "{app}\engine\apps\Python312\Lib\site-packages\PIL"
Type: filesandordirs; Name: "{app}\engine\apps\Python312\Lib\site-packages\pillow-*.dist-info"
; the same for the packages that are newer since 0.7.0
Type: filesandordirs; Name: "{app}\engine\apps\Python312\Lib\site-packages\GDAL-*.egg-info"
Type: filesandordirs; Name: "{app}\engine\apps\Python312\Lib\site-packages\certifi"
Type: filesandordirs; Name: "{app}\engine\apps\Python312\Lib\site-packages\certifi-*.dist-info"
Type: filesandordirs; Name: "{app}\engine\apps\Python312\Lib\site-packages\pyarrow"
Type: filesandordirs; Name: "{app}\engine\apps\Python312\Lib\site-packages\pyarrow-*.dist-info"
Type: files; Name: "{app}\engine\bin\libpdal_plugin_reader_arrow.dll"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppName}"; Tasks: desktopicon

[INI]
; The choice of the privacy page. It goes into the engine's global settings file, which the launcher passes with
; --globalsettingsfile: a default that a value in the user's own profile overrides, so the program's own switch
; (support.py: "Check for updates automatically") keeps working. The stamp changes only when the choice changes;
; the program then drops an older value of its own (support.apply_installer_choice).
Filename: "{app}\app\config\qgis_global_settings.ini"; Section: "biruni"; Key: "check-updates"; String: "{code:UpdateCheckValue}"
Filename: "{app}\app\config\qgis_global_settings.ini"; Section: "biruni"; Key: "installer-choice"; String: "{code:UpdateCheckStamp}"
; The language of the first start: the one chosen for the installation. A default too, so a language chosen in the
; program wins; an installation that is upgraded keeps the default it had.
Filename: "{app}\app\config\qgis_global_settings.ini"; Section: "locale"; Key: "userLocale"; String: "{code:FirstLanguage}"

[Registry]
; Offer Biruni GIS in "Open with" for QGIS projects without taking over the default app.
Root: HKA; Subkey: "Software\Classes\BiruniGIS.Project"; ValueType: string; ValueName: ""; ValueData: "{cm:ProjectFile}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\BiruniGIS.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"",0"
Root: HKA; Subkey: "Software\Classes\BiruniGIS.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKA; Subkey: "Software\Classes\.qgz\OpenWithProgids"; ValueType: none; ValueName: "BiruniGIS.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.qgs\OpenWithProgids"; ValueType: none; ValueName: "BiruniGIS.Project"; Flags: uninsdeletevalue
; ArcGIS Pro projects, maps and layer files open in Biruni GIS from "Open with" (never as the default).
Root: HKA; Subkey: "Software\Classes\.aprx\OpenWithProgids"; ValueType: none; ValueName: "BiruniGIS.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.mapx\OpenWithProgids"; ValueType: none; ValueName: "BiruniGIS.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.lyrx\OpenWithProgids"; ValueType: none; ValueName: "BiruniGIS.Project"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\engine\apps\Python312\python.exe"; Parameters: "-I ""{tmp}\trim_engine.py"" ""{app}\engine"""; StatusMsg: "{cm:PreparingEngine}"; Flags: runhidden waituntilterminated
Filename: "{cmd}"; Parameters: "/c """"{app}\app\scripts\engine-postinstall.bat"" ""{app}\engine"""""; StatusMsg: "{cm:PreparingEngine}"; Flags: runhidden waituntilterminated
; "add rule" adds a second rule of the same name, so the ones of an earlier installation go first.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Biruni GIS GPS (UDP)"""; Flags: runhidden waituntilterminated; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Biruni GIS GPS (TCP)"""; Flags: runhidden waituntilterminated; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Biruni GIS GPS (browser)"""; Flags: runhidden waituntilterminated; Check: IsAdminInstallMode
; Phone GPS: let phones on the network reach Biruni on the NMEA port only (UDP + TCP 10110).
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Biruni GIS GPS (UDP)"" dir=in action=allow protocol=UDP profile=private,domain localport=10110 program=""{app}\engine\bin\qgis-bin.exe"""; Flags: runhidden waituntilterminated; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Biruni GIS GPS (TCP)"" dir=in action=allow protocol=TCP profile=private,domain localport=10110 program=""{app}\engine\bin\qgis-bin.exe"""; Flags: runhidden waituntilterminated; Check: IsAdminInstallMode
; Phone GPS without an app: the phone's browser opens an HTTPS page on this PC (TCP 10111).
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Biruni GIS GPS (browser)"" dir=in action=allow protocol=TCP profile=private,domain localport=10111 program=""{app}\engine\bin\qgis-bin.exe"""; Flags: runhidden waituntilterminated; Check: IsAdminInstallMode
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Biruni GIS GPS (UDP)"""; Flags: runhidden; RunOnceId: "DelFwUdp"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Biruni GIS GPS (TCP)"""; Flags: runhidden; RunOnceId: "DelFwTcp"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Biruni GIS GPS (browser)"""; Flags: runhidden; RunOnceId: "DelFwBrowser"

[UninstallDelete]
; files generated after installation (engine environment, Python caches)
Type: filesandordirs; Name: "{app}\engine"
Type: filesandordirs; Name: "{app}\app"
; the copies of the program that updates put in the user's folder (nothing of the user's own is kept there)
Type: filesandordirs; Name: "{localappdata}\Biruni GIS\updates"
Type: dirifempty; Name: "{localappdata}\Biruni GIS"

[Code]
{ Privacy page. SignPath Foundation's terms: software that sends data to systems the user did not name must describe
  it in a privacy policy, show the policy during installation, and offer an installation option to turn it off.
  The only thing Biruni GIS sends by itself is the update check (update/client.py). Silent installs: /NOUPDATECHECK
  turns it off, /UPDATECHECK turns it on; with neither the choice of the earlier installation is kept (on at first). }
var
  PrivacyPage: TWizardPage;
  UpdateCheckBox: TNewCheckBox;
  StampText, LanguageText: String;

function SwitchGiven(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then
      Result := True;
end;

function InitialUpdateCheck: Boolean;
begin
  if SwitchGiven('/NOUPDATECHECK') then
    Result := False
  else if SwitchGiven('/UPDATECHECK') then
    Result := True
  else
    Result := GetPreviousData('UpdateCheck', 'yes') <> 'no';
end;

function UpdateCheckOn: Boolean;
begin
  Result := UpdateCheckBox.Checked;
end;

function UpdateCheckValue(Param: String): String;
begin
  if UpdateCheckOn then Result := 'true' else Result := 'false';
end;

function UpdateCheckStamp(Param: String): String;
var
  Choice, Before: String;
begin
  if StampText = '' then begin
    Choice := 'no';
    if UpdateCheckOn then Choice := 'yes';
    Before := GetPreviousData('UpdateCheck', '');
    StampText := GetPreviousData('UpdateCheckStamp', '');
    if (Before <> Choice) or (StampText = '') then
      StampText := GetDateTimeString('yyyymmddhhnnss', #0, #0);
  end;
  Result := StampText;
end;

function FirstLanguage(Param: String): String;
begin
  if LanguageText = '' then begin
    LanguageText := GetPreviousData('FirstLanguage', '');
    if LanguageText = '' then
      if (GetPreviousData('UpdateCheckStamp', '') = '') and (ActiveLanguage = 'arabic') then
        LanguageText := 'ar'
      else
        LanguageText := 'en_US';
  end;
  Result := LanguageText;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'FirstLanguage', FirstLanguage(''));
  if UpdateCheckOn then
    SetPreviousData(PreviousDataKey, 'UpdateCheck', 'yes')
  else
    SetPreviousData(PreviousDataKey, 'UpdateCheck', 'no');
  SetPreviousData(PreviousDataKey, 'UpdateCheckStamp', UpdateCheckStamp(''));
end;

procedure OpenPrivacyPolicy(Sender: TObject);
var
  ErrorCode: Integer;
begin
  ShellExec('open', CustomMessage('PrivacyUrl'), '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
end;

function NewText(const Caption: String; Top: Integer): TNewStaticText;
begin
  Result := TNewStaticText.Create(PrivacyPage);
  Result.Parent := PrivacyPage.Surface;
  Result.Left := 0;
  Result.Top := Top;
  Result.Width := PrivacyPage.SurfaceWidth;
  Result.AutoSize := True;
  Result.WordWrap := True;
  Result.Caption := Caption;
end;

procedure InitializeWizard;
var
  Text1, Text2, Link: TNewStaticText;
begin
  PrivacyPage := CreateCustomPage(wpSelectTasks, CustomMessage('PrivacyTitle'), CustomMessage('PrivacyDesc'));
  Text1 := NewText(CustomMessage('PrivacyText1'), 0);
  Text2 := NewText(CustomMessage('PrivacyText2'), Text1.Top + Text1.Height + ScaleY(10));
  Link := NewText(CustomMessage('PrivacyLink'), Text2.Top + Text2.Height + ScaleY(10));
  Link.Font.Style := [fsUnderline];
  Link.Font.Color := clBlue;
  Link.Cursor := crHand;
  Link.OnClick := @OpenPrivacyPolicy;
  UpdateCheckBox := TNewCheckBox.Create(PrivacyPage);
  UpdateCheckBox.Parent := PrivacyPage.Surface;
  UpdateCheckBox.Left := 0;
  UpdateCheckBox.Top := Link.Top + Link.Height + ScaleY(18);
  UpdateCheckBox.Width := PrivacyPage.SurfaceWidth;
  UpdateCheckBox.Caption := CustomMessage('UpdateCheckBox');
  UpdateCheckBox.Checked := InitialUpdateCheck;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
var
  S: String;
begin
  S := '';
  if MemoDirInfo <> '' then S := S + MemoDirInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then S := S + MemoTasksInfo + NewLine + NewLine;
  S := S + CustomMessage('MemoUpdateCheck') + NewLine + Space;
  if UpdateCheckOn then S := S + CustomMessage('MemoOn') else S := S + CustomMessage('MemoOff');
  Result := S;
end;
