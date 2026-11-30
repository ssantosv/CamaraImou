[Setup]
AppName=Camara Imou Control
AppVersion=1.0
DefaultDirName={autopf}\CamaraImouControl
DefaultGroupName=Camara Imou Control
OutputBaseFilename=CamaraImouControl-Instalador
Compression=lzma2/ultra64
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
SetupIconFile=camara-imou-control.ico
LicenseFile=LICENSE.txt
CloseApplications=yes
RestartApplications=no

[Files]
Source: "dist\CamaraImou-Control\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "CamaraImou.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "ffmpeg.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "config.ini"; DestDir: "{app}"; Flags: ignoreversion
Source: "camara-imou-control.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "*.dll"; DestDir: "{app}"; Flags: ignoreversion
Source: "UnityCaptureFilter64.dll"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD-PARTY.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Camara Imou Control"; Filename: "{app}\CamaraImou-Control.exe"
Name: "{commondesktop}\Camara Imou Control"; Filename: "{app}\CamaraImou-Control.exe"

[Run]
Filename: "{sys}\regsvr32.exe"; Parameters: "/s ""{app}\UnityCaptureFilter64.dll"""; Flags: runhidden; StatusMsg: "Registrando Unity Capture..."

[UninstallRun]
Filename: "{sys}\regsvr32.exe"; Parameters: "/u /s ""{app}\UnityCaptureFilter64.dll"""; Flags: runhidden