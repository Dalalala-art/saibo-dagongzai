[Setup]
AppId=DalalalaArt.SaiboStudio
AppName=赛博打工崽
AppVersion=1.4.0
AppPublisher=Dalalala-art
AppPublisherURL=https://github.com/Dalalala-art/saibo-dagongzai
DefaultDirName={localappdata}\Programs\SaiboStudio
UsePreviousAppDir=yes
DisableDirPage=auto
DefaultGroupName=赛博打工崽
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
SetupIconFile={#Stage}\windows\Studio.ico
UninstallDisplayIcon={app}\SaiboStudio.exe
UninstallDisplayName=赛博打工崽 1.4.0
OutputBaseFilename=SaiboStudio-1.4.0-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no
SetupLogging=no
SetupMutex=SaiboStudioInstaller
AppMutex=Local\SaiboStudio-4899
[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userdesktop}\赛博打工崽"; Filename: "{app}\SaiboStudio.exe"; WorkingDir: "{app}"
Name: "{group}\赛博打工崽"; Filename: "{app}\SaiboStudio.exe"; WorkingDir: "{app}"
Name: "{group}\使用说明"; Filename: "{app}\Windows使用说明.txt"
[Run]
Filename: "{app}\SaiboStudio.exe"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent; Description: "打开赛博打工崽"; Check: ManualInstall
[Messages]
WelcomeLabel1=安装赛博打工崽
WelcomeLabel2=为当前用户安装 Windows 版本。%n%n工作台会在本机浏览器打开。首次使用需要登录自己的 Codex 账号，并在页面中确认下载视频组件和语音模型。%n%n安装和卸载均保留用户任务与成片。
SelectDirLabel3=选择程序安装位置
ButtonInstall=安装
ButtonNext=下一步
ButtonBack=上一步
ButtonCancel=取消
ButtonFinish=完成
FinishedHeadingLabel=赛博打工崽已安装
FinishedLabel=已创建桌面和开始菜单快捷方式。

[Code]
function ManualInstall(): Boolean;
begin
  { The update helper verifies the installed version before reopening it. }
  Result := ExpandConstant('{param:SAIBOUPDATE|0}') <> '1';
end;
