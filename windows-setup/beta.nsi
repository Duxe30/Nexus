Unicode true
Target amd64-unicode
RequestExecutionLevel user
Name "NEXUS Desktop 1.4.2 Direct Beta"
OutFile "NEXUS-1.4.2-Direct-beta-Windows-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\NEXUS Desktop\1.4.2-Direct-beta"
SetCompressor /SOLID zlib
CRCCheck force
VIProductVersion "1.4.2.0"
VIAddVersionKey "FileDescription" "NEXUS Desktop 1.4.2 Direct Beta Setup"
VIAddVersionKey "FileVersion" "1.4.2.0"
VIAddVersionKey "ProductName" "NEXUS Desktop"
VIAddVersionKey "LegalCopyright" "Copyright © 2026 Dhergam Labib (Duxe30)"
!include "MUI2.nsh"
!define MUI_ICON "package\Nexus.ico"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Nexus.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Arabic"
!define APPKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\NEXUS-1.4.2-Direct-beta"
Section "NEXUS"
 SetShellVarContext current
 SetOutPath "$INSTDIR"
 File /r "package\*"
 WriteUninstaller "$INSTDIR\Uninstall.exe"
 CreateShortcut "$DESKTOP\NEXUS 1.4.2 Direct Beta.lnk" "$INSTDIR\Nexus.exe"
 CreateShortcut "$SMPROGRAMS\NEXUS 1.4.2 Direct Beta.lnk" "$INSTDIR\Nexus.exe"
 WriteRegStr HKCU "${APPKEY}" "DisplayName" "NEXUS Desktop 1.4.2 Direct Beta"
 WriteRegStr HKCU "${APPKEY}" "DisplayVersion" "1.4.2 Direct Beta"
 WriteRegStr HKCU "${APPKEY}" "DisplayIcon" "$INSTDIR\Nexus.exe"
 WriteRegStr HKCU "${APPKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
 WriteRegDWORD HKCU "${APPKEY}" "NoModify" 1
 WriteRegDWORD HKCU "${APPKEY}" "NoRepair" 1
SectionEnd
Section "Uninstall"
 SetShellVarContext current
 Delete "$DESKTOP\NEXUS 1.4.2 Direct Beta.lnk"
 Delete "$SMPROGRAMS\NEXUS 1.4.2 Direct Beta.lnk"
 !include "remove.nsh"
 Delete "$INSTDIR\Uninstall.exe"
 RMDir "$INSTDIR"
 DeleteRegKey HKCU "${APPKEY}"
SectionEnd
