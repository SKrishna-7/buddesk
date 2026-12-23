; Bud Desk for Windows — Standalone NSIS Installer (per-user, no Python required)
Unicode True
!include "MUI2.nsh"
!include "FileFunc.nsh"

!ifndef APP_VERSION
  !define APP_VERSION "0.9.0"
!endif
!ifndef STAGE_DIR
  !define STAGE_DIR "stage"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "BudDesk-Setup-${APP_VERSION}.exe"
!endif

!define APP_NAME "Bud Desk"
!define APP_PUBLISHER "Bud Desk contributors"
!define REG_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\BudDesk"

Name "${APP_NAME} ${APP_VERSION}"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\BudDesk"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64

; Icons & branding
!define MUI_ICON "${STAGE_DIR}\bud-desk.ico"
!define MUI_UNICON "${STAGE_DIR}\bud-desk.ico"
!define MUI_ABORTWARNING

; Wizard pages
!define MUI_WELCOMEPAGE_TEXT "Bud Desk uses Qt, PySide6 and Shiboken under LGPLv3. Installed license notices include instructions for obtaining the library sources and using a compatible replacement."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES

; Finish page with "Launch Bud Desk" checkbox checked by default
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Launch ${APP_NAME}"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchBudDesk
!insertmacro MUI_PAGE_FINISH

; Uninstaller pages
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductName" "${APP_NAME}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "LegalCopyright" "Bud Desk contributions: Copyright (c) 2026 Suresh Krishnan. See installed notices."
VIAddVersionKey /LANG=${LANG_ENGLISH} "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileDescription" "${APP_NAME} Setup"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductVersion" "${APP_VERSION}"

Function .onInit
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\BudDesk"
FunctionEnd

Function un.onInit
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\BudDesk"
FunctionEnd

Function LaunchBudDesk
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\bud_desk_win.py"'
FunctionEnd

Section "${APP_NAME} (required)" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"

  ; Copy staged application + embedded Python + Windows wheels
  File /r "${STAGE_DIR}\*.*"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; Start Menu shortcuts
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  SetOutPath "$INSTDIR"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" \
    "$INSTDIR\python\pythonw.exe" '"$INSTDIR\bud_desk_win.py"' \
    "$INSTDIR\bud-desk.ico" 0 SW_SHOWNORMAL "" "Bluetooth headphone battery and listening controls"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\Uninstall ${APP_NAME}.lnk" \
    "$INSTDIR\Uninstall.exe" "" "$INSTDIR\bud-desk.ico" 0

  ; Add/Remove Programs registration (per-user HKCU — no admin required)
  WriteRegStr HKCU "${REG_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${REG_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${REG_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKCU "${REG_KEY}" "DisplayIcon" "$INSTDIR\bud-desk.ico"
  WriteRegStr HKCU "${REG_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${REG_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${REG_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${REG_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${REG_KEY}" "NoRepair" 1

  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${REG_KEY}" "EstimatedSize" "$0"
SectionEnd

!if /FileExists "${STAGE_DIR}/../aap-driver-setup.exe"
Section "AirPods noise control driver" SecDriver
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "/oname=aap-driver-setup.exe" "${STAGE_DIR}/../aap-driver-setup.exe"
  ClearErrors
  ExecShellWait "runas" "$PLUGINSDIR\aap-driver-setup.exe" "" SW_SHOWNORMAL $0
  IfErrors driver_failed
  StrCmp $0 3010 driver_reboot
  StrCmp $0 0 driver_done driver_failed
  driver_reboot:
  SetRebootFlag true
  Goto driver_done
  driver_failed:
  MessageBox MB_OK|MB_ICONEXCLAMATION "The AirPods driver was not installed. Other Bud Desk controls are available." /SD IDOK
  driver_done:
SectionEnd
!endif

Section "Desktop shortcut" SecDesktop
  SetOutPath "$INSTDIR"
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" \
    "$INSTDIR\python\pythonw.exe" '"$INSTDIR\bud_desk_win.py"' \
    "$INSTDIR\bud-desk.ico" 0 SW_SHOWNORMAL "" "Bluetooth headphone battery and listening controls"
SectionEnd

LangString DESC_SecMain ${LANG_ENGLISH} "Installs ${APP_NAME} with its bundled runtime (no Python required)."
LangString DESC_SecDesktop ${LANG_ENGLISH} "Places a ${APP_NAME} shortcut on your Desktop."
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} $(DESC_SecMain)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} $(DESC_SecDesktop)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "/oname=remove-installation.ps1" "remove-installation.ps1"
  ClearErrors
  ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\remove-installation.ps1"' $0
  IfErrors cleanup_failed
  StrCmp $0 0 cleanup_done
  cleanup_failed:
  SetErrorLevel 1
  Abort "Unable to safely remove the Bud Desk installation."
  cleanup_done:
  Delete "$DESKTOP\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\Uninstall ${APP_NAME}.lnk"
  RMDir "$SMPROGRAMS\${APP_NAME}"
  DeleteRegKey HKCU "${REG_KEY}"
SectionEnd
