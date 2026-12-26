; Compilé par outils/compiler.py, qui fournit Version, Source et Sortie.
#ifdef Essai
  #define Nom "OverDomo Essai"
#else
  #define Nom "OverDomo"
#endif

[Setup]
#ifdef Essai
AppId=OverDomo-Essai
PrivilegesRequired=lowest
#else
AppId={{6B0F7C1E-52B7-4B0E-9C55-0D9C3F1E7A42}
PrivilegesRequired=admin
#endif
AppName={#Nom}
AppVersion={#Version}
AppVerName={#Nom} {#Version}
AppPublisher=OverDomo
VersionInfoVersion={#Version}
DefaultDirName={autopf}\{#Nom}
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Sortie}
OutputBaseFilename=OverDomo-Setup-{#Version}
SetupIconFile=..\overdomo\icone.ico
UninstallDisplayIcon={app}\OverDomo.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
; Windows relit les icônes à la fin de l'installation.
ChangesAssociations=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Nom}"; Filename: "{app}\OverDomo.exe"; AppUserModelID: "Calinourses.OverDomo"
Name: "{autodesktop}\{#Nom}"; Filename: "{app}\OverDomo.exe"; AppUserModelID: "Calinourses.OverDomo"; Tasks: bureau

[Run]
Filename: "{app}\OverDomo.exe"; Description: "Lancer OverDomo"; Flags: postinstall nowait skipifsilent runasoriginaluser
; Mise à jour depuis le programme : il se ferme, puis on le rouvre.
Filename: "{app}\OverDomo.exe"; Flags: nowait runasoriginaluser; Check: Relancer

[UninstallRun]
Filename: "{app}\OverDomo.exe"; Parameters: "quitter"; Flags: runhidden; RunOnceId: "Quitter"

[Code]
function Relancer: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/RELANCER') = 0 then
      Result := True;
end;
