Unicode true
RequestExecutionLevel user
SetCompressor /SOLID zlib
ManifestDPIAware true
Name "Operon Studio"
OutFile "operon-${VERSION}-setup-windows-x86_64.exe"
InstallDir "$LOCALAPPDATA\Programs\Operon Studio"
BrandingText "Operon Studio ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "Operon Studio"
VIAddVersionKey "FileDescription" "Operon Studio · Windows x64"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Operon contributors"

!include "MUI2.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
!include "payload.nsh"

!define REGKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Operon-Studio"
!define LINK "Operon Studio.lnk"
!define MARKER ".operon-studio-install"
!define EXE "Operon Studio.exe"
!define MUI_ICON "operon.ico"
!define MUI_UNICON "operon.ico"
!define MUI_WELCOMEPAGE_TEXT "$(Welcome)"
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE CheckDestination
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "$(RemovePrompt)"
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "SimpChinese"

LangString Welcome ${LANG_SIMPCHINESE} "将在当前用户下安装 Operon Studio。$\r$\n$\r$\n请选择空目录。首次启动时可创建本机管理员账户，请妥善保存初始密码和恢复密钥。请另行下载算子库与算子所需的 Python 运行时。"
LangString Welcome ${LANG_ENGLISH} "Install the Operon Studio for this user.$\r$\n$\r$\nChoose an empty folder. On first launch, create the local administrator and save the initial password and recovery secret. Download the operator libraries and their Python runtime separately."
LangString RemovePrompt ${LANG_SIMPCHINESE} "请先退出 Operon。卸载将保留 workspace 工作区和自行添加的文件。"
LangString RemovePrompt ${LANG_ENGLISH} "Close Operon first. Your workspace and added files will be retained."
LangString BadPath ${LANG_SIMPCHINESE} "请选择路径较短的本地空目录。不能使用目录链接或覆盖已有文件。"
LangString BadPath ${LANG_ENGLISH} "Choose an empty local folder with a short path. Linked folders and existing files are not supported."
LangString Conflict ${LANG_SIMPCHINESE} "当前用户已有 Operon Studio 安装或快捷方式。请先检查并卸载旧版。"
LangString Conflict ${LANG_ENGLISH} "Operon Studio is already registered or a shortcut exists. Check and uninstall the previous copy first."
LangString InstallError ${LANG_SIMPCHINESE} "未能完成安装。请检查磁盘空间和目录权限。"
LangString InstallError ${LANG_ENGLISH} "Setup could not finish. Check disk space and directory permissions."
LangString RemoveError ${LANG_SIMPCHINESE} "无法安全卸载。请关闭 Operon，检查安装目录、链接和文件权限后重试。"
LangString RemoveError ${LANG_ENGLISH} "Unable to uninstall safely. Close Operon and check the installation path, links and permissions before trying again."

Var NoReg

Function .onInit
  ${IfNot} ${IsNativeAMD64}
    MessageBox MB_OK|MB_ICONSTOP "Operon Studio requires Windows x64." /SD IDOK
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
; both extraction and the uninstaller's generated inventory.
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

Section "Operon Studio"
  Call CheckDestination
  SetOutPath "$INSTDIR"
  IfErrors failed
  SetOverwrite off
  File /r "Operon\*"
  IfErrors failed
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  IfErrors failed
  FileOpen $0 "$INSTDIR\${MARKER}" w
  IfErrors failed
  FileWriteUTF16LE $0 "Operon Studio ${VERSION}|$INSTDIR|$NoReg"
  FileClose $0
  IfErrors failed
  ${If} $NoReg != 1
    SetOutPath "$INSTDIR"
    CreateShortcut "$SMPROGRAMS\${LINK}" "$INSTDIR\${EXE}"
    CreateShortcut "$DESKTOP\${LINK}" "$INSTDIR\${EXE}"
    WriteRegStr HKCU "${REGKEY}" "DisplayName" "Operon Studio"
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

Function un.CannotRemove
  MessageBox MB_OK|MB_ICONSTOP "$(RemoveError)" /SD IDOK
  SetErrorLevel 6
  Abort
FunctionEnd

Function un.CheckFolder
  Pop $0
  System::Call 'kernel32::GetFileAttributesW(w r0) i.r1 ?e'
  Pop $2
  ${If} $1 == -1
    ${If} $2 != 2
    ${AndIf} $2 != 3
      Call un.CannotRemove
    ${EndIf}
  ${Else}
    IntOp $1 $1 & 0x410
    IntCmp $1 16 +2
    Call un.CannotRemove
  ${EndIf}
FunctionEnd

Section "Uninstall"
  SetShellVarContext current
  SetRegView 64
  Call un.CheckPath
  IfErrors failed
  FileOpen $0 "$INSTDIR\${MARKER}" r
  IfErrors failed
  FileReadUTF16LE $0 $1
  FileClose $0
  IfErrors failed
  ${If} $1 == "Operon Studio ${VERSION}|$INSTDIR|1"
    StrCpy $NoReg 1
  ${ElseIf} $1 != "Operon Studio ${VERSION}|$INSTDIR|"
    Goto failed
  ${EndIf}
  !insertmacro CheckFolders
  ; Don't start removing the runtime while the application is still open.
  !macro CheckClosed FILE
    ${If} ${FileExists} "$INSTDIR\${FILE}"
      System::Call 'kernel32::CreateFileW(w "$INSTDIR\${FILE}",i 0x40000000,i 0,p 0,i 3,i 0,p 0) p.r0'
      StrCmp $0 -1 failed
      System::Call 'kernel32::CloseHandle(p r0)'
    ${EndIf}
  !macroend
  !insertmacro CheckClosed "${EXE}"
  !insertmacro CheckClosed "python\python.exe"
  !insertmacro CheckClosed "python\python312.dll"
  ClearErrors
  !insertmacro RemoveFiles
  ${If} $NoReg != 1
    ReadRegStr $0 HKCU "${REGKEY}" "InstallLocation"
    ${If} $0 == $INSTDIR
      Delete "$SMPROGRAMS\${LINK}"
      Delete "$DESKTOP\${LINK}"
      DeleteRegKey HKCU "${REGKEY}"
    ${EndIf}
  ${EndIf}
  Delete "$INSTDIR\${MARKER}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  SetErrorLevel 0
  Goto done
  failed:
    Call un.CannotRemove
  done:
SectionEnd
