; Cais installer (Inno Setup 6). Built by packaging\build.ps1, which passes AppVersion and Stage.
; Per-user install (no admin): %LOCALAPPDATA%\Programs\Cais. User data stays in %LOCALAPPDATA%\Cais
; and is NOT removed on uninstall.

#ifndef AppVersion
  #error AppVersion not defined (run packaging\build.ps1)
#endif
#ifndef Stage
  #error Stage not defined (run packaging\build.ps1)
#endif

#define AppName "Cais"
#define AppPublisher "antufelipe"
#define AppUrl "https://github.com/antufelipe/cais"
#define Pyw "{app}\runtime\pythonw.exe"

[Setup]
AppId={{C686F5E2-8D0E-41E9-912E-79A570C878A3}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
DefaultDirName={localappdata}\Programs\Cais
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\LICENSE
SetupIconFile=..\assets\cais.ico
UninstallDisplayIcon={app}\app\assets\cais.ico
UninstallDisplayName={#AppName}
OutputBaseFilename=Cais-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[CustomMessages]
en.ProtocolTask=Register the cais:// link (clicking a Windows notification opens the tab)
ptbr.ProtocolTask=Registrar o link cais:// (clicar num aviso do Windows abre a aba)
en.LaunchApp=Open Cais
ptbr.LaunchApp=Abrir o Cais

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "protocol"; Description: "{cm:ProtocolTask}"

[InstallDelete]
; Clean upgrade: replace the runtime and the app code entirely (user data lives elsewhere)
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\app"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{#Pyw}"; Parameters: """{app}\app\app.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\assets\cais.ico"; AppUserModelID: "Cais.App"
Name: "{autodesktop}\{#AppName}"; Filename: "{#Pyw}"; Parameters: """{app}\app\app.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\assets\cais.ico"; AppUserModelID: "Cais.App"; Tasks: desktopicon

[Run]
Filename: "{#Pyw}"; Parameters: """{app}\app\co\protocolo.py"" --registrar --data-dir ""{localappdata}\Cais"""; WorkingDir: "{app}\app"; Flags: runhidden waituntilterminated; Tasks: protocol
Filename: "{#Pyw}"; Parameters: """{app}\app\app.py"""; WorkingDir: "{app}\app"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{#Pyw}"; Parameters: """{app}\app\co\protocolo.py"" --remover"; WorkingDir: "{app}\app"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveProtocol"

[UninstallDelete]
; Bytecode caches written at runtime
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\runtime"
