Unicode true
RequestExecutionLevel user
SetCompressor /SOLID zlib
ManifestDPIAware true
Name "OperonSI Studio"
OutFile "operonsi-${VERSION}-setup-windows-x86_64.exe"
InstallDir "$LOCALAPPDATA\Programs\OperonSI Studio"
BrandingText "OperonSI Studio ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "OperonSI Studio"
VIAddVersionKey "FileDescription" "OperonSI Studio · Windows x64"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Operon contributors"

!include "MUI2.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"

!define REGKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\OperonSI-Studio"
!define LINK "OperonSI Studio.lnk"
!define MARKER ".operonsi-studio-install"
!define EXE "OperonSI Studio.exe"
!define MUI_ICON "operonsi.ico"
!define MUI_UNICON "operonsi.ico"
!define MUI_WELCOMEPAGE_TEXT "$(Welcome)"
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE CheckDestination
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "SimpChinese"

LangString Welcome ${LANG_SIMPCHINESE} "将在当前用户下安装 OperonSI Studio。$\r$\n$\r$\n请选择空目录。首次启动时可创建本机所有者账户，请妥善保存初始密码和恢复密钥。请另行下载算子库与算子所需的 Python 运行时。"
LangString Welcome ${LANG_ENGLISH} "Install the OperonSI Studio for this user.$\r$\n$\r$\nChoose an empty folder. On first launch, create the local owner and save the initial password and recovery secret. Download the operator libraries and their Python runtime separately."
LangString RemovePrompt ${LANG_SIMPCHINESE} "由本机安装者管理 60 天卸载计划。可查看、预约或取消。仅在确认预约后开始倒计时，到期将永久移除本根及工作区。现在打开管理窗口吗？"
LangString RemovePrompt ${LANG_ENGLISH} "The local installer account can inspect, schedule or cancel removal. Confirming a schedule will permanently remove this root and its workspace in 60 days. Open the management console?"
LangString BadPath ${LANG_SIMPCHINESE} "请选择路径较短的本地空目录。不能使用目录链接或覆盖已有文件。"
LangString BadPath ${LANG_ENGLISH} "Choose an empty local folder with a short path. Linked folders and existing files are not supported."
LangString Conflict ${LANG_SIMPCHINESE} "当前用户已有 OperonSI Studio 安装或快捷方式。请先检查并卸载旧版。"
LangString Conflict ${LANG_ENGLISH} "OperonSI Studio is already registered or a shortcut exists. Check and uninstall the previous copy first."
LangString InstallError ${LANG_SIMPCHINESE} "未能完成安装。请检查磁盘空间和目录权限。"
LangString InstallError ${LANG_ENGLISH} "Setup could not finish. Check disk space and directory permissions."
LangString RemoveError ${LANG_SIMPCHINESE} "未能管理卸载计划。请检查安装目录、系统账户和文件权限。"
LangString RemoveError ${LANG_ENGLISH} "Unable to manage scheduled removal. Check the installation, system account and permissions."

Var NoReg

Function .onInit
  ${IfNot} ${IsNativeAMD64}
    MessageBox MB_OK|MB_ICONSTOP "OperonSI Studio requires Windows x64." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  SetShellVarContext current
  SetRegView 64
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/NOREG" $1
  ${IfNot} ${Errors}
    StrCpy $NoReg 1
    Return
  ${EndIf}
  ClearErrors
  ReadRegStr $0 HKCU "${REGKEY}" "UninstallString"
  ${If} $0 != ""
  ${OrIf} ${FileExists} "$SMPROGRAMS\${LINK}"
  ${OrIf} ${FileExists} "$DESKTOP\${LINK}"
    MessageBox MB_OK|MB_ICONSTOP "$(Conflict)" /SD IDOK
    SetErrorLevel 3
    Abort
  ${EndIf}
FunctionEnd

; Check each ancestor as well as the destination. A junction can redirect
; both extraction and the local removal console.
!macro CheckPath PREFIX
Function ${PREFIX}CheckPath
  StrLen $0 $INSTDIR
  ${If} $0 > 95
    Goto bad
  ${EndIf}
  StrCpy $0 $INSTDIR 2 1
  StrCmp $0 ":\" 0 bad
  StrCpy $0 $INSTDIR
  loop:
    System::Call 'kernel32::GetFileAttributesW(w r0) i.r1 ?e'
    Pop $2
    ${If} $1 == -1
      ${If} $2 != 2
      ${AndIf} $2 != 3
        Goto bad
      ${EndIf}
    ${Else}
      IntOp $1 $1 & 0x410
      IntCmp $1 16 +1 bad bad
    ${EndIf}
    ${GetParent} "$0" $0
    StrLen $1 $0
    IntCmp $1 2 done done loop
  done:
    ClearErrors
    Return
  bad:
    SetErrors
FunctionEnd
!macroend
!insertmacro CheckPath ""
!insertmacro CheckPath "un."

Function CheckDestination
  Call CheckPath
  IfErrors bad
  IfFileExists "$INSTDIR\*.*" 0 ok
  System::Call 'shlwapi::PathIsDirectoryEmptyW(w "$INSTDIR") i.r0'
  StrCmp $0 1 ok
  bad:
    MessageBox MB_OK|MB_ICONSTOP "$(BadPath)" /SD IDOK
    SetErrorLevel 4
    Abort
  ok:
    ClearErrors
    SetErrorLevel 0
FunctionEnd

Section "OperonSI Studio"
  Call CheckDestination
  SetOutPath "$INSTDIR"
  IfErrors failed
  SetOverwrite off
  File /r "OperonSI\*"
  IfErrors failed
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  IfErrors failed
  FileOpen $0 "$INSTDIR\${MARKER}" w
  IfErrors failed
  FileWriteUTF16LE $0 "OperonSI Studio ${VERSION}|$INSTDIR|$NoReg"
  FileClose $0
  IfErrors failed
  nsExec::ExecToStack /TIMEOUT=60000 '"$INSTDIR\python\python.exe" -I -B -X utf8 -m operonsi.removal_windows record'
  Pop $0
  Pop $1
  StrCmp $0 0 +2
  Goto failed
  ${If} $NoReg != 1
    SetOutPath "$INSTDIR"
    CreateShortcut "$SMPROGRAMS\${LINK}" "$INSTDIR\${EXE}"
    CreateShortcut "$DESKTOP\${LINK}" "$INSTDIR\${EXE}"
    WriteRegStr HKCU "${REGKEY}" "DisplayName" "OperonSI Studio"
    WriteRegStr HKCU "${REGKEY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${REGKEY}" "DisplayIcon" "$INSTDIR\${EXE}"
    WriteRegStr HKCU "${REGKEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${REGKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${REGKEY}" "NoModify" 1
    WriteRegDWORD HKCU "${REGKEY}" "NoRepair" 1
    IfErrors failed
  ${EndIf}
  SetErrorLevel 0
  Goto done
  failed:
    MessageBox MB_OK|MB_ICONSTOP "$(InstallError)" /SD IDOK
    SetErrorLevel 5
    Abort
  done:
SectionEnd

; Only the local menu can schedule or cancel removal (docs/protocol/identity.md).
; Quit during initialization so NSIS never displays an uninstall-complete page.
Function un.onInit
  SetShellVarContext current
  SetRegView 64
  Call un.CheckPath
  IfErrors failed
  !macro CheckLocalFile NAME
    System::Call 'kernel32::GetFileAttributesW(w "$INSTDIR\${NAME}") i.r0'
    IntOp $0 $0 & 0x410
    IntCmp $0 0 +2
    Goto failed
  !macroend
  !insertmacro CheckLocalFile "${MARKER}"
  !insertmacro CheckLocalFile "uninstall.cmd"
  FileOpen $0 "$INSTDIR\${MARKER}" r
  IfErrors failed
  FileReadUTF16LE $0 $1
  FileClose $0
  IfErrors failed
  ${If} $1 != "OperonSI Studio ${VERSION}|$INSTDIR|1"
  ${AndIf} $1 != "OperonSI Studio ${VERSION}|$INSTDIR|"
    Goto failed
  ${EndIf}
  IfSilent cancelled
  MessageBox MB_OKCANCEL|MB_DEFBUTTON2|MB_ICONINFORMATION "$(RemovePrompt)" IDCANCEL cancelled
  SetOutPath "$INSTDIR"
  IfErrors failed
  ExecWait '"$SYSDIR\cmd.exe" /D /V:OFF /C .\uninstall.cmd' $0
  IfErrors failed
  StrCmp $0 0 +2
  Goto failed
  SetErrorLevel 0
  Quit
  cancelled:
    SetErrorLevel 8
    Quit
  failed:
    MessageBox MB_OK|MB_ICONSTOP "$(RemoveError)" /SD IDOK
    SetErrorLevel 6
    Quit
FunctionEnd

Section "Uninstall"
  ; No immediate removal path.
SectionEnd
