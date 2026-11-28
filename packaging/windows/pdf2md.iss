; Installationsprogramm für Windows (Inno Setup 6), gebaut von:
;     python scripts/build_offline.py windows-x64 --installer
; Installiert ohne Administratorrechte nach %LOCALAPPDATA%\Programs\pdf2md, legt einen Eintrag im
; Startmenü an (auf Wunsch auch auf dem Desktop) und lässt sich über „Apps“ wieder entfernen.
; SourceDir (fertiger Paketordner), OutDir und AppVersion kommen vom Build-Skript.

#ifndef SourceDir
  #error SourceDir fehlt (Paketordner mit python\, app\ und pdf2md.exe)
#endif
#ifndef OutDir
  #define OutDir "."
#endif
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1D2C8E-4B7A-4E35-9C1F-2D8B5A7E9C31}
AppName=pdf2md
AppVersion={#AppVersion}
AppVerName=pdf2md {#AppVersion}
AppPublisher=pdf2md
AppPublisherURL=https://github.com/endofpen/pdf2md
AppSupportURL=https://github.com/endofpen/pdf2md/issues
DefaultDirName={localappdata}\Programs\pdf2md
DefaultGroupName=pdf2md
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=pdf2md-setup-windows-x64
SetupIconFile={#SourceDir}\pdf2md.ico
UninstallDisplayIcon={app}\pdf2md.exe
UninstallDisplayName=pdf2md
WizardStyle=modern
Compression=lzma2/normal
SolidCompression=yes
CloseApplications=yes
ShowLanguageDialog=no

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; alte Bibliotheken einer früheren Version nicht liegen lassen
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\pdf2md"; Filename: "{app}\pdf2md.exe"; WorkingDir: "{app}"; Comment: "Dokumente zu Markdown für lokale LLMs"
Name: "{autodesktop}\pdf2md"; Filename: "{app}\pdf2md.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\pdf2md.exe"; Description: "pdf2md jetzt starten"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; laufendes pdf2md (nur das aus diesem Ordner) vor dem Entfernen beenden
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like '{app}\*' } | Stop-Process -Force"""; Flags: runhidden; RunOnceId: "StopPdf2md"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"
