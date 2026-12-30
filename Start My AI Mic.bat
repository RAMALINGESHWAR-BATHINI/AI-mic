@echo off
rem My AI Mic — one-click launcher.
rem Chrome/Edge 136+ ignore --load-extension, so this opens the extensions
rem page and the extension folder together; loading takes 3 clicks (once).

set "EXT_DIR=%~dp0my-ai-mic-extension"

set "BROWSER="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "BROWSER=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "BROWSER=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not defined BROWSER if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"

if not defined BROWSER (
  echo No Chrome or Edge found. Install one, then load the extension from:
  echo   %EXT_DIR%
  pause
  exit /b 1
)

echo Opening your browser's extensions page and the extension folder...
start "" "%BROWSER%" "chrome://extensions"
timeout /t 2 >nul
start "" explorer.exe "%EXT_DIR%"

echo.
echo  ============================================================
echo   MY AI MIC - 3 QUICK STEPS (one time only):
echo.
echo   1. In the extensions page: turn ON  Developer mode
echo      (toggle, top-right corner)
echo   2. Click  Load unpacked  (top-left)
echo   3. In the folder window that just opened, click
echo      "Select folder"  (the my-ai-mic-extension folder itself)
echo.
echo   Done. The bar appears on Google Meet / Discord Web /
echo   WhatsApp Web / Zoom Web / Teams. After this one time,
echo   just open your browser normally - it stays installed.
echo  ============================================================
echo.
timeout /t 30 >nul
