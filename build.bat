@echo off
setlocal
cd /d "%~dp0"
if not "%~1"=="" (
    echo Usage: build.bat
    echo Output: gta-script-hub.exe in the project root.
    exit /b 2
)
if not exist ".venv\Scripts\python.exe" (
    py -3.13 -m venv .venv
    if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -m ensurepip --upgrade
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --distpath . --workpath artifacts\build tools\gta-script-hub.spec
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" tools\verify_build.py --executable gta-script-hub.exe
if errorlevel 1 exit /b 1
echo Build verified: %CD%\gta-script-hub.exe
