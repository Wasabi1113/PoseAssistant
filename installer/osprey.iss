; Builds Pose-Assistant-Setup.exe with Inno Setup (free).
; Run:  ISCC.exe /DAppVersion=1.0.0 installer\osprey.iss
; The GitHub workflow does this for you whenever you push a version tag.

#define AppName "Pose Assistant"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{55265971-8A89-4A37-868A-A0B4F9B8255B}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Osprey Racing
; Per user install: no administrator prompt, and the program runs at the same
; permission level as SOLIDWORKS, which the COM link needs.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName=Osprey Racing
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=Pose-Assistant-Setup
SetupIconFile=..\osprey_aero\web\favicon.ico
UninstallDisplayIcon={app}\osprey_aero\web\favicon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; Shortcuts from before the program was renamed.
Type: files; Name: "{autoprograms}\Osprey Pose Assistant.lnk"
Type: files; Name: "{autodesktop}\Osprey Pose Assistant.lnk"
Type: files; Name: "{autoprograms}\Osprey Aero Assistant.lnk"
Type: files; Name: "{autodesktop}\Osprey Aero Assistant.lnk"
; Clear old program files first so a new version never mixes with leftovers.
Type: filesandordirs; Name: "{app}\osprey_aero"

[Files]
Source: "..\python\*"; DestDir: "{app}\python"; Excludes: "__pycache__,*.sldprt,*.sldasm,*.step,*.stp,*.stl,*.iges,*.igs,*.obj,*.x_t,car.json,car.step"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\osprey_aero\*"; DestDir: "{app}\osprey_aero"; Excludes: "__pycache__,*.sldprt,*.sldasm,*.step,*.stp,*.stl,*.iges,*.igs,*.obj,*.x_t,car.json,car.step"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\run_osprey_aero.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[UninstallDelete]
; Removing the program also removes everything it saved or downloaded.
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\OspreyDynamicModel"
Type: files; Name: "{%USERPROFILE}\.osprey_dynamic_model.json"

[Icons]
; The shortcuts start pythonw.exe directly, so no command window ever appears.
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\run_osprey_aero.py"""; WorkingDir: "{app}"; IconFilename: "{app}\osprey_aero\web\favicon.ico"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\run_osprey_aero.py"""; WorkingDir: "{app}"; IconFilename: "{app}\osprey_aero\web\favicon.ico"; Tasks: desktopicon

[Run]
; A normal install offers "Open now". A quiet install (an update) opens it again.
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\run_osprey_aero.py"""; WorkingDir: "{app}"; Description: "Open {#AppName}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\run_osprey_aero.py"""; WorkingDir: "{app}"; Flags: nowait; Check: ShouldRelaunch

[Code]
// An update reopens the program. The launcher installs quietly too and
// passes /NOLAUNCH=1 so the program does not pop up on its own.
function ShouldRelaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:NOLAUNCH|0}') <> '1');
end;
