; SPDX-License-Identifier: GPL-3.0-or-later
; Copyright (C) 2026 Anderson Dantas Duarte
; Instalador Windows x64 do CANBUS Studio (Inno Setup 6)
; Compilado por scripts\build_installer.ps1, que define AppVersion, SourceDir, OutputDir e RootDir.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef RootDir
  #define RootDir "..\.."
#endif
#ifndef SourceDir
  #define SourceDir RootDir + "\build\installer\app"
#endif
#ifndef OutputDir
  #define OutputDir RootDir + "\dist"
#endif

#define AppName "CANBUS Studio"
#define AppExe "CANBUS-Studio.exe"
#define AppDataFolder "CANBUS-Studio"
#define AppAuthor "Anderson Dantas Duarte"
#define AppUrl "https://github.com/andersonrizada/CanBUS_Studio"

[Setup]
AppId={{8E2C6F4A-3B7D-4C1E-9A55-2F0D6B1C7E93}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppAuthor}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
AppCopyright=Copyright (C) 2026 {#AppAuthor} — GPL-3.0-or-later
VersionInfoCompany={#AppAuthor}
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
VersionInfoProductTextVersion={#AppVersion}
VersionInfoTextVersion={#AppVersion}
VersionInfoCopyright=Copyright (C) 2026 {#AppAuthor} — GPL-3.0-or-later
VersionInfoDescription={#AppName} — Instalador
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Instalação por usuário (sem admin) ou para todos os usuários (com elevação), à escolha
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile={#RootDir}\LICENSE
InfoBeforeFile={#RootDir}\packaging\inno\info_before.txt
SetupIconFile={#RootDir}\src\canbus_studio\resources\icons\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppVersion}
OutputDir={#OutputDir}
OutputBaseFilename=CANBUS-Studio-Setup-{#AppVersion}-x64
Compression=lzma2/ultra64
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
brazilianportuguese.AssocGroup=Associar arquivos ao {#AppName}:
english.AssocGroup=Associate files with {#AppName}:
brazilianportuguese.AssocDbc=Bancos de dados CAN (.dbc)
english.AssocDbc=CAN databases (.dbc)
brazilianportuguese.AssocCapture=Capturas CAN (.blf, .asc)
english.AssocCapture=CAN captures (.blf, .asc)
brazilianportuguese.RemoveData=Deseja também remover os dados do usuário (banco de dados, capturas, scripts e logs) em:%n%n%1%n%nEsta ação não pode ser desfeita.
english.RemoveData=Do you also want to remove user data (database, captures, scripts and logs) in:%n%n%1%n%nThis cannot be undone.
brazilianportuguese.DbcDesc=Banco de dados CAN (DBC)
english.DbcDesc=CAN database (DBC)
brazilianportuguese.CaptureDesc=Captura CAN
english.CaptureDesc=CAN capture

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "assocdbc"; Description: "{cm:AssocDbc}"; GroupDescription: "{cm:AssocGroup}"; Flags: unchecked
Name: "assoccap"; Description: "{cm:AssocCapture}"; GroupDescription: "{cm:AssocGroup}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autoprograms}\{#AppName} — Virtual CAN (demonstração)"; Filename: "{app}\{#AppExe}"; Parameters: "--virtual"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; .dbc
Root: HKA; Subkey: "Software\Classes\.dbc\OpenWithProgids"; ValueType: string; ValueName: "CANBUSStudio.dbc"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assocdbc
Root: HKA; Subkey: "Software\Classes\CANBUSStudio.dbc"; ValueType: string; ValueName: ""; ValueData: "{cm:DbcDesc}"; Flags: uninsdeletekey; Tasks: assocdbc
Root: HKA; Subkey: "Software\Classes\CANBUSStudio.dbc\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"; Tasks: assocdbc
Root: HKA; Subkey: "Software\Classes\CANBUSStudio.dbc\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: assocdbc
; .blf / .asc
Root: HKA; Subkey: "Software\Classes\.blf\OpenWithProgids"; ValueType: string; ValueName: "CANBUSStudio.capture"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assoccap
Root: HKA; Subkey: "Software\Classes\.asc\OpenWithProgids"; ValueType: string; ValueName: "CANBUSStudio.capture"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assoccap
Root: HKA; Subkey: "Software\Classes\CANBUSStudio.capture"; ValueType: string; ValueName: ""; ValueData: "{cm:CaptureDesc}"; Flags: uninsdeletekey; Tasks: assoccap
Root: HKA; Subkey: "Software\Classes\CANBUSStudio.capture\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"; Tasks: assoccap
Root: HKA; Subkey: "Software\Classes\CANBUSStudio.capture\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: assoccap
; Registro do aplicativo (abrir com…)
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".dbc"; ValueData: ""; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".blf"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".asc"; ValueData: ""

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\{#AppDataFolder}');
    if DirExists(DataDir) and (not UninstallSilent) then
    begin
      if MsgBox(FmtMessage(CustomMessage('RemoveData'), [DataDir]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
