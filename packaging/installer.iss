; SPDX-License-Identifier: GPL-3.0-or-later
; Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
; Inno Setup 6:  ISCC /DVersion=0.15.0 packaging\installer.iss
#ifndef Version
  #error Give the version: ISCC /DVersion=x.y.z
#endif
[Setup]
AppId={{6C0B7B0E-3B1D-4C5E-9E0A-C1A2B5D37F13}
AppName=CymaRoom
AppVersion={#Version}
AppPublisher=Acoustic.gr - P. Karampatzakis
AppContact=info@acoustic.gr
AppCopyright=© 2026 Acoustic.gr - P. Karampatzakis
LicenseFile=..\LICENSE
DefaultDirName={localappdata}\Programs\CymaRoom
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\CymaRoom.exe
OutputDir=..\dist
OutputBaseFilename=CymaRoom-{#Version}-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"
Name: "plugin"; Description: "Install the IngeTrazo plugin"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\CymaRoom\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\CymaRoom"; Filename: "{app}\CymaRoom.exe"
Name: "{autodesktop}\CymaRoom"; Filename: "{app}\CymaRoom.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CymaRoom.exe"; Parameters: "--install-plugin"; Tasks: plugin; StatusMsg: "Installing the IngeTrazo plugin..."
Filename: "{app}\CymaRoom.exe"; Description: "Start CymaRoom"; Flags: nowait postinstall skipifsilent
