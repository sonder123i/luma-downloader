; Luma Downloader Inno Setup 6 Installer Script
; Per-user install (no UAC prompt), solid LZMA2 compression, safe data-preserving
; upgrade/uninstall, AppUserModelID shortcuts, and antivirus-friendly retry tips.
;
; Build via:
;   python scripts/build_inno_setup.py --zip <portable.zip> --out-dir <dir>
;
; Note: Avoid lzma2/ultra64 (high memory and higher 360/AV heuristic false-positive
; rate during silent extraction). Default is lzma2/max; use lzma2/normal if needed.

#ifndef SourceDir
  #error "SourceDir must be defined (extracted portable bundle directory)."
#endif
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#ifndef CompressionMode
  #define CompressionMode "lzma2/max"
#endif
#ifndef OutputDir
  #define OutputDir "build/inno"
#endif
#ifndef OutputBaseFilename
  #define OutputBaseFilename "Luma-Setup"
#endif
#ifndef UiBuildDir
  #error "UiBuildDir must be defined (modern WPF uninstaller shell directory)."
#endif
#ifndef UseChineseIsl
  #define UseChineseIsl "0"
#endif

#define MyAppName "Luma Downloader · 微光下载器"
#define MyShortName "Luma"
#define MyClassicName "Luma 经典界面"
#define MyAppId "{{B9D3A74E-6C12-4F5A-8B2E-4C7A1E8F9D01}"
#define MyAumid "LumaDownloader.Desktop"
#define MyPublisher "Luma Downloader"
#define MyRepoUrl "https://github.com/sonder123i/luma-downloader"
#define MyPythonExe "{app}\runtime\python\pythonw.exe"
#define MyIconPath "{app}\link_downloader\assets\luma.ico"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVerName=Luma Downloader {#AppVersion}
AppVersion={#AppVersion}
AppPublisher={#MyPublisher}
AppPublisherURL={#MyRepoUrl}
AppSupportURL={#MyRepoUrl}/issues
AppUpdatesURL={#MyRepoUrl}/releases
DefaultDirName={code:GetDefaultInstallDir}
DefaultGroupName=LinkDesktop
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}
SetupIconFile={#SourceDir}\link_downloader\assets\luma.ico
UninstallDisplayIcon={#MyIconPath}
UninstallDisplayName={#MyAppName}
LicenseFile={#SourceDir}\LICENSE
Compression={#CompressionMode}
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ChangesEnvironment=no
Uninstallable=yes

[Languages]
#if UseChineseIsl == "1"
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; Antivirus-friendly guidance inspired by real Windows user reports:
; 360 / Huorong / PC Manager often temporarily lock newly unpacked files.
ErrorCreatingTemp=创建临时文件失败。%n%n这通常不是安装包损坏，多半是 360、火绒、电脑管家或 Defender 正在扫描或拦截临时文件。%n请等待几秒后点击「重试」，或将安装目录加入安全软件白名单后重试。%n（切勿点「跳过」，否则可能导致程序无法正常打开。）
ErrorRenamingTemp=写入目标文件失败。%n%n这多半是 360、火绒、电脑管家等安全软件正在查杀或占用了刚解压的文件。%n请等待几秒后点击「重试」，不要点「跳过」，否则可能导致程序无法打开。
ErrorReplacingExistingFile=替换旧版本文件失败。%n%n请确认 Luma 主窗口、后台下载任务及托盘图标均已完全退出；若仍提示被占用，多半是安全软件正在扫描该文件。%n请稍等几秒后点击「重试」，不要点「跳过」，否则可能导致程序打不开。

[CustomMessages]
DesktopIconTask=创建桌面快捷方式（Luma）
LaunchAfterInstall=立即打开 Luma
ClassicShortcutDesc=Luma 经典界面（五页回退入口）
MainShortcutDesc=Luma 微光下载器

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIconTask}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startmenuicon"; Description: "添加到开始菜单（Luma）"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Modern WPF uninstaller shell: registered as the visible/quiet uninstall entry point.
Source: "{#UiBuildDir}\Luma-Uninstall.exe"; DestDir: "{app}"; Flags: ignoreversion

[INI]
; Marker read by link_downloader.next_ui.updater_bridge so in-app silent updates
; invoke Inno Setup flags instead of legacy WindowsSetup.cs --silent-update flags.
Filename: "{app}\luma-install.ini"; Section: "install"; Key: "kind"; String: "inno"
Filename: "{app}\luma-install.ini"; Section: "install"; Key: "version"; String: "{#AppVersion}"

[InstallDelete]
; Clean obsolete shortcut labels from pre-dual-shortcut builds only.
; Never touch %LOCALAPPDATA%\LinkDownloadDesktop or user downloads.
Type: files; Name: "{group}\Luma 工作台.lnk"
Type: files; Name: "{group}\Link 链接下载.lnk"
Type: files; Name: "{group}\Link 光学工作台.lnk"

[Icons]
Name: "{group}\{#MyShortName}"; Filename: "{#MyPythonExe}"; Parameters: "-E -s -B -m link_downloader --next-ui"; WorkingDir: "{app}"; IconFilename: "{#MyIconPath}"; Comment: "{cm:MainShortcutDesc}"; AppUserModelID: "{#MyAumid}"; Tasks: startmenuicon
Name: "{group}\{#MyClassicName}"; Filename: "{#MyPythonExe}"; Parameters: "-E -s -B -m link_downloader --classic"; WorkingDir: "{app}"; IconFilename: "{#MyIconPath}"; Comment: "{cm:ClassicShortcutDesc}"; AppUserModelID: "{#MyAumid}"; Tasks: startmenuicon
Name: "{autodesktop}\{#MyShortName}"; Filename: "{#MyPythonExe}"; Parameters: "-E -s -B -m link_downloader --next-ui"; WorkingDir: "{app}"; IconFilename: "{#MyIconPath}"; Comment: "{cm:MainShortcutDesc}"; AppUserModelID: "{#MyAumid}"; Tasks: desktopicon

[UninstallDelete]
Type: files; Name: "{app}\luma-install.ini"
Type: files; Name: "{app}\Luma-Uninstall.exe"

[Run]
Filename: "{#MyPythonExe}"; Parameters: "-E -s -B -m link_downloader --next-ui"; WorkingDir: "{app}"; Description: "{cm:LaunchAfterInstall}"; Flags: nowait postinstall skipifsilent
Filename: "{#MyPythonExe}"; Parameters: "-E -s -B -m link_downloader --next-ui"; WorkingDir: "{app}"; Flags: nowait skipifnotsilent; Check: ShouldRelaunchSilent

[Code]
function GetDefaultInstallDir(Param: string): string;
var
  LegacyDir: string;
begin
  { Preserve legacy %LOCALAPPDATA%\Programs\LinkDesktop if an existing install lives there. }
  LegacyDir := ExpandConstant('{localappdata}\Programs\LinkDesktop');
  if DirExists(LegacyDir) and FileExists(LegacyDir + '\runtime\python\pythonw.exe') then
    Result := LegacyDir
  else
    Result := ExpandConstant('{localappdata}\Programs\LumaDownloader');
end;

function ShouldRelaunchSilent: Boolean;
begin
  { Triggered by in-app updater via /LUMA_RELAUNCH=1 during silent updates. }
  Result := ExpandConstant('{param:LUMA_RELAUNCH|0}') = '1';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  UiLang: string;
  ModernUninstaller: string;
  UninstallKey: string;
begin
  if CurStep <> ssPostInstall then Exit;
  UiLang := ExpandConstant('{param:UiLang|zh-CN}');
  if UiLang <> 'en-US' then UiLang := 'zh-CN';
  SetIniString('ui', 'lang', UiLang, ExpandConstant('{app}\luma-install.ini'));
  RegWriteStringValue(HKCU, 'Software\LumaDownloader\Setup', 'Language', UiLang);

  { Inno writes its own uninstall entry; point it at the modern WPF uninstaller
    while keeping unins000.exe/unins000.dat as the data removal kernel. }
  UninstallKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyAppId}';
  ModernUninstaller := ExpandConstant('{app}\Luma-Uninstall.exe');
  if FileExists(ModernUninstaller) then begin
    RegWriteStringValue(HKCU, UninstallKey, 'UninstallString', '"' + ModernUninstaller + '"');
    RegWriteStringValue(HKCU, UninstallKey, 'QuietUninstallString',
      '"' + ModernUninstaller + '" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART');
    RegWriteStringValue(HKCU, UninstallKey, 'DisplayIcon', ModernUninstaller + ',0');
  end;
end;
