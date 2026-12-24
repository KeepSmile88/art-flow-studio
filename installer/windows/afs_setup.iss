; =============================================================================
; AFS (Art Flow Studio) — Windows Inno Setup 6 安装程序脚本
; 说明：
;   由 .github/workflows/release.yml 或本地 ISCC.exe 编译生成最终 Setup.exe。
;   支持命令行传参覆盖版本号、Nuitka 输出目录与图标路径：
;     ISCC.exe /DAppVersion=V1.0-pre /DSourceDir=..\..\dist\main.dist ^
;              /DOutputDir=..\..\release_out /DIconFile=..\..\assets\icon.ico ^
;              installer\windows\afs_setup.iss
; =============================================================================

#ifndef AppVersion
  #define AppVersion "V1.0-pre"
#endif

#ifndef AppName
  #define AppName "AFS (Art Flow Studio)"
#endif

#ifndef AppShortName
  #define AppShortName "AFS"
#endif

#ifndef AppExeName
  #define AppExeName "FlowStudioPro.exe"
#endif

#ifndef AppPublisher
  #define AppPublisher "Art Flow Studio"
#endif

#ifndef SourceDir
  #define SourceDir "..\..\dist\main.dist"
#endif

#ifndef OutputDir
  #define OutputDir "..\..\release_out"
#endif

#ifndef IconFile
  #define IconFile "..\..\assets\icon.ico"
#endif

[Setup]
; 固定 AppId：后续版本覆盖安装时自动识别旧版本并平滑升级（勿随意修改）
AppId={{8D6B4F7A-9C3E-4E91-9A5E-7F1B2C3D4E5F}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppShortName}
DefaultGroupName={#AppName}
AllowNoIcons=yes
; 优先当前用户免管理员安装，同时允许用户切换为全机安装（电脑小白零阻力）
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
; 高速压缩（适配含完整 AI 引擎的大体积包，避免 ultra64 在 CI Runner 上耗尽内存与超时）
Compression=lzma2/fast
SolidCompression=no
WizardStyle=modern
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
OutputDir={#OutputDir}
OutputBaseFilename=AFS-ArtFlowStudio-{#AppVersion}-Windows-x64-Setup
; 若覆盖安装时主程序正在运行，自动提示关闭并在安装后重启
CloseApplications=yes
RestartApplications=yes

[Languages]
; 默认使用 Inno Setup 全环境内置语言包（确保 GitHub Actions windows-latest 100% 编译通过）
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 (Create a desktop shortcut)"; GroupDescription: "附加任务 (Additional tasks):"

[Files]
; 打包 Nuitka standalone 产出的全部程序、DLL、assets/、extension/、skills/
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"
Name: "{autoprograms}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "立即启动 {#AppName} (首次启动可一键安装依赖组件)"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时仅清理安装目录内的运行缓存，保留用户 %LOCALAPPDATA%\FlowStudioPro 数据与产出图库
Type: filesandordirs; Name: "{app}\__pycache__"
