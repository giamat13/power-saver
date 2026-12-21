[Setup]
AppName=PowerNap
AppVersion=1.0
AppPublisher=GIAMAT13
AppPublisherURL=https://github.com/GIAMAT13/power-saver
DefaultDirName={autopf}\PowerNap
DefaultGroupName=PowerNap
PrivilegesRequired=lowest
OutputDir=..\Output
OutputBaseFilename=PowerNap-Setup
Compression=lzma2/fast
SolidCompression=no
UninstallDisplayIcon={app}\PowerNap.exe
InfoBeforeFile=install_notice.txt

[Files]
Source: "..\dist\PowerNap\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\PowerNap"; Filename: "{app}\PowerNap.exe"
Name: "{userstartup}\PowerNap"; Filename: "{app}\PowerNap.exe"; Tasks: autostart

[Tasks]
Name: "autostart"; Description: "Start PowerNap with Windows"

[Run]
Filename: "{app}\PowerNap.exe"; Description: "Start PowerNap"; Flags: postinstall nowait skipifsilent
