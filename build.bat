@echo off
setlocal
cd /d "%~dp0"
set "HUB_DIST_DIR=%~1"
if not defined HUB_DIST_DIR set "HUB_DIST_DIR=dist"
if not exist ".venv\Scripts\python.exe" (
    py -3.13 -m venv .venv
    if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -m ensurepip --upgrade
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --distpath "%HUB_DIST_DIR%" gta-script-hub.spec
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" tools\verify_build.py --executable "%HUB_DIST_DIR%\gta-script-hub.exe"
if errorlevel 1 exit /b 1
echo Build verified: %HUB_DIST_DIR%\gta-script-hub.exe
