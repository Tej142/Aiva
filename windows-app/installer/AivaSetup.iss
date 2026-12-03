#define MyAppName "AIVA"
#define MyAppPublisher "AIVA"
#define MyAppURL "https://aivaserve.duckdns.org"
#define MyAppExeName "Aiva.Desktop.exe"

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

#ifndef PublishDir
  #define PublishDir "..\src\Aiva.Desktop\bin\x64\Release\net8.0-windows10.0.19041.0\win-x64\publish"
#endif

[Setup]
AppId={{8D6E8B24-1E4C-4F62-9D1C-6A2F4F8E3B91}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\AIVA
DefaultGroupName=AIVA
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=AIVA-Setup
SetupIconFile=..\src\Aiva.Desktop\Assets\aiva.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=yes
MinVersion=10.0.17763

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#PublishDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\AIVA"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\AIVA"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,AIVA}"; Flags: nowait postinstall skipifsilent
