Unicode True
Name "Bud Desk AirPods driver"
OutFile "${DRIVER_SETUP}"
RequestExecutionLevel admin
SilentInstall silent
!include "x64.nsh"

Section
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "${DRIVER_DIR}\NTPodsAAP.inf"
  File "${DRIVER_DIR}\NTPodsAAP.cat"
  File "${DRIVER_DIR}\NTPodsAAP.sys"
  ${DisableX64FSRedirection}
  ExecWait '"$SYSDIR\pnputil.exe" /add-driver "$PLUGINSDIR\NTPodsAAP.inf" /install' $0
  IfErrors driver_error
  SetErrorLevel $0
  Goto done
  driver_error:
  SetErrorLevel 1
  done:
  ${EnableX64FSRedirection}
SectionEnd
