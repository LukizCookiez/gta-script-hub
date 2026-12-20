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
".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m ensurepip --upgrade
    if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" tools\make_version_info.py
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --distpath . --workpath artifacts\build tools\gta-script-hub.spec
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" tools\verify_build.py --executable gta-script-hub.exe
if errorlevel 1 exit /b 1
echo Build verified: %CD%\gta-script-hub.exe

if not defined SIGN_CERT_PFX goto :done
if not defined SIGN_CERT_PASSWORD (
    echo ERROR: SIGN_CERT_PFX is set but SIGN_CERT_PASSWORD is missing.
    exit /b 1
)
if not defined SIGN_TIMESTAMP_URL set "SIGN_TIMESTAMP_URL=http://timestamp.sectigo.com"
set "SIGNTOOL=signtool"
where signtool >nul 2>nul
if errorlevel 1 (
    if defined SIGNTOOL_PATH (
        set "SIGNTOOL=%SIGNTOOL_PATH%"
    ) else (
        echo ERROR: signtool.exe was not found on PATH and SIGNTOOL_PATH is not set.
        exit /b 1
    )
)
echo Signing %CD%\gta-script-hub.exe...
"%SIGNTOOL%" sign /fd sha256 /td sha256 /tr "%SIGN_TIMESTAMP_URL%" /f "%SIGN_CERT_PFX%" /p "%SIGN_CERT_PASSWORD%" "%CD%\gta-script-hub.exe"
if errorlevel 1 (
    echo ERROR: Signing gta-script-hub.exe failed.
    exit /b 1
)
echo Signed: %CD%\gta-script-hub.exe

:done
endlocal
exit /b 0
