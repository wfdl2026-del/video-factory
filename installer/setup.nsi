Unicode True
SetCompressor /SOLID lzma
RequestExecutionLevel user
Name "视频工作台"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\VideoWorkbench\${VERSION}"
ShowInstDetails show
BrandingText "视频工作台 ${VERSION}"

!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"

!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "将为当前用户安装视频工作台。$\r$\n$\r$\n工作台在本机运行，用 Edge 窗口打开。Python 和草稿组件已包含在安装包中，安装时需联网准备 FFmpeg 和 FFprobe。$\r$\n$\r$\n点击「安装」开始。"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchWorkbench
!define MUI_FINISHPAGE_RUN_TEXT "打开视频工作台"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Function LaunchWorkbench
  Exec '"$INSTDIR\runtime\pythonw.exe" -I -X utf8 "$INSTDIR\launch.pyw"'
FunctionEnd

Function .onInit
  ${IfNot} ${AtLeastWin10}
  ${OrIfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "请在 64 位 Windows 10 或 11 安装视频工作台。" /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
FunctionEnd

; Stop the console that runs from $INSTDIR (its runtime files are in use while it runs). Exit code 3: a task is in progress.
!macro StopConsole un
Function ${un}StopConsole
  IfFileExists "$INSTDIR\launch.pyw" 0 done
  IfFileExists "$INSTDIR\runtime\python.exe" 0 done
  nsExec::Exec '"$INSTDIR\runtime\python.exe" -I -X utf8 "$INSTDIR\launch.pyw" --stop'
  Pop $0
  ${If} $0 == "3"
    MessageBox MB_ICONEXCLAMATION "视频工作台还有任务在进行。请等任务完成，或在工作台左下角点「退出工作台」后再试。" /SD IDOK
    SetErrorLevel 3
    Abort
  ${EndIf}
  done:
FunctionEnd
!macroend
!insertmacro StopConsole ""
!insertmacro StopConsole "un."

Section "安装视频工作台"
  SetShellVarContext current
  Call StopConsole
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}\*"
  DetailPrint "正在准备 FFmpeg 和 FFprobe，首次安装需要联网。"
  nsExec::ExecToLog /TIMEOUT=120000 '"$INSTDIR\runtime\python.exe" -I -X utf8 -u "$INSTDIR\install_ffmpeg.py"'
  Pop $0
  ${If} $0 != "0"
    MessageBox MB_ICONSTOP "FFmpeg 安装未完成。请检查网络后重新运行本安装程序。" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\视频工作台"
  CreateShortCut "$SMPROGRAMS\视频工作台\视频工作台 ${VERSION}.lnk" \
    "$INSTDIR\runtime\pythonw.exe" '-I -X utf8 "$INSTDIR\launch.pyw"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VideoWorkbench-${VERSION}" \
    "DisplayName" "视频工作台 ${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VideoWorkbench-${VERSION}" \
    "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VideoWorkbench-${VERSION}" \
    "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Call un.StopConsole
  Delete "$SMPROGRAMS\视频工作台\视频工作台 ${VERSION}.lnk"
  RMDir "$SMPROGRAMS\视频工作台"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VideoWorkbench-${VERSION}"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\workbench"
  Delete "$INSTDIR\launch.pyw"
  Delete "$INSTDIR\install_ffmpeg.py"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\.release"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
