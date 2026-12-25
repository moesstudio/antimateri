!macro _ANTIMATERI_STOP_BACKGROUND
  DetailPrint "Stopping Antimateri background processes..."
  nsExec::ExecToLog 'taskkill /F /IM Antimateri.exe /T'
  nsExec::ExecToLog 'taskkill /F /IM antimateri-desktop.exe /T'
  nsExec::ExecToLog 'taskkill /F /IM antimateri-backend.exe /T'
  nsExec::ExecToLog "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -Command $\"Get-Process -Name cloudflared -ErrorAction SilentlyContinue | Where-Object { $$_.Path -and $$_.Path.StartsWith('$INSTDIR', [System.StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force -ErrorAction SilentlyContinue$\""
  Sleep 500
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro _ANTIMATERI_STOP_BACKGROUND
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro _ANTIMATERI_STOP_BACKGROUND
!macroend
