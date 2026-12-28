; Compilé par outils/compiler.py, qui fournit Version, Publiee, Source et Sortie.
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
OutputBaseFilename=OverDomo-Setup-{#Publiee}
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
// Désinstallation demandée dans la page « Système » : /CONFIRME=1 (la question est déjà posée) /ATTENDRE=<processus à attendre>
function OpenProcess(Acces: LongWord; Heriter: BOOL; Pid: LongWord): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(H: THandle; Ms: LongWord): LongWord;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(H: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

function InitializeUninstall: Boolean;
var
  Pid: LongWord;
  H: THandle;
begin
  Result := True;
  Pid := StrToIntDef(ExpandConstant('{param:ATTENDRE|0}'), 0);
  if Pid = 0 then
    Exit;
  H := OpenProcess($00100000, False, Pid);  // SYNCHRONIZE
  if H <> 0 then
  begin
    WaitForSingleObject(H, 60000);
    CloseHandle(H);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
#ifndef Essai
  if CurUninstallStep = usUninstall then
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'OverDomo');
#endif
  if (CurUninstallStep = usDone) and (ExpandConstant('{param:CONFIRME|0}') = '1') then
    MsgBox('OverDomo a été désinstallé.', mbInformation, MB_OK);
end;

function Relancer: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/RELANCER') = 0 then
      Result := True;
end;
