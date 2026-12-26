; Установщик для Windows. Собирает scripts/build_windows.py.
#ifndef AppVersion
  #error Укажите /DAppVersion=…
#endif

[Setup]
AppId={{7E0C3B5A-4C1D-4B7F-9A52-0B7E5D220A11}
AppName=ObjectMap AI
AppVersion={#AppVersion}
AppVerName=ObjectMap AI {#AppVersion}
AppPublisher=Сухарев Александр Алексеевич
DefaultDirName={autopf}\ObjectMap AI
DefaultGroupName=ObjectMap AI
DisableProgramGroupPage=yes
; Права администратора не нужны: программа ставится для текущего пользователя.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\..\dist\license.txt
SetupIconFile=objectmap.ico
UninstallDisplayIcon={app}\ObjectMap.exe
OutputDir=..\..\dist
OutputBaseFilename=ObjectMap-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; При обновлении файлы прежней версии не должны остаться рядом с новыми.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\ObjectMap\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ObjectMap AI"; Filename: "{app}\ObjectMap.exe"
Name: "{autodesktop}\ObjectMap AI"; Filename: "{app}\ObjectMap.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ObjectMap.exe"; Description: "{cm:LaunchProgram,ObjectMap AI}"; Flags: nowait postinstall skipifsilent

; Помещения, фотографии и копии лежат в %LOCALAPPDATA%\ObjectMap и при удалении программы сохраняются.
