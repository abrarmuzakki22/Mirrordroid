@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if exist "%~dp0dist\MirrorDroid\MirrorDroid.exe" (
    call :ENSURE_DESKTOP_SHORTCUT "%~dp0dist\MirrorDroid\MirrorDroid.exe"
    start "" "%~dp0dist\MirrorDroid\MirrorDroid.exe" %*
    exit /b 0
)

if exist "%~dp0MirrorDroid.exe" (
    call :ENSURE_DESKTOP_SHORTCUT "%~dp0MirrorDroid.exe"
    start "" "%~dp0MirrorDroid.exe" %*
    exit /b 0
)

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    call :ENSURE_DESKTOP_SHORTCUT "%~dp0Launch_MirrorDroid.vbs"
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0mirrordroid_view.py" %*
    exit /b 0
)

echo ============================================================
echo   MirrorDroid - Penyiapan & Instalasi Otomatis Pertama Kali
echo   Menyiapkan environment, membangun MirrorDroid.exe, dan
echo   memasang shortcut di Desktop. Mohon tunggu sebentar...
echo ============================================================
echo.

where uv >nul 2>nul
if %ERRORLEVEL% EQU 0 goto :USE_UV

where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    py -3.12 --version >nul 2>nul
    if %ERRORLEVEL% EQU 0 (
        echo [1/3] Membuat environment Python 3.12 lokal ^(.venv^)...
        py -3.12 -m venv "%~dp0.venv"
        if exist "%~dp0.venv\Scripts\python.exe" goto :PIP_INSTALL
    )
    echo [1/3] Membuat environment Python lokal ^(.venv^)...
    py -3 -m venv "%~dp0.venv"
    if exist "%~dp0.venv\Scripts\python.exe" goto :PIP_INSTALL
)

where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    echo [1/3] Membuat environment Python lokal ^(.venv^)...
    python -m venv "%~dp0.venv"
    if exist "%~dp0.venv\Scripts\python.exe" goto :PIP_INSTALL
)

:BOOTSTRAP_UV
echo [1/3] Menyiapkan runtime Python 3.12 otomatis ^(uv^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
set "PATH=%USERPROFILE%\.local\bin;%LocalAppData%\Programs\uv;%PATH%"

:USE_UV
echo [1/3] Menyiapkan Python 3.12 dan dependensi MirrorDroid...
uv venv "%~dp0.venv" --python 3.12 --clear
if %ERRORLEVEL% NEQ 0 goto :FAIL
uv pip install --python "%~dp0.venv\Scripts\python.exe" -r "%~dp0requirements.txt" pyinstaller
if %ERRORLEVEL% NEQ 0 goto :FAIL
goto :BUILD_AND_INSTALL

:PIP_INSTALL
echo [2/3] Menginstal dependensi MirrorDroid...
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt" pyinstaller
if %ERRORLEVEL% NEQ 0 (
    echo [INFO] Pip gagal pada versi Python ini, beralih ke runtime Python 3.12 otomatis...
    goto :BOOTSTRAP_UV
)

:BUILD_AND_INSTALL
echo.
echo [3/3] Membangun MirrorDroid.exe dan memasang shortcut di Desktop...
"%~dp0.venv\Scripts\python.exe" "%~dp0scripts\build_executable.py"
if exist "%~dp0dist\MirrorDroid\MirrorDroid.exe" (
    call :ENSURE_DESKTOP_SHORTCUT "%~dp0dist\MirrorDroid\MirrorDroid.exe"
    echo.
    echo [OK] MirrorDroid.exe terpasang di Desktop! Membuka aplikasi...
    start "" "%~dp0dist\MirrorDroid\MirrorDroid.exe" %*
    exit /b 0
)

echo [INFO] Build .exe dilewati, membuat shortcut Desktop ke launcher...
call :ENSURE_DESKTOP_SHORTCUT "%~dp0Launch_MirrorDroid.vbs"
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0mirrordroid_view.py" %*
exit /b 0

:ENSURE_DESKTOP_SHORTCUT
set "SC_TARGET=%~1"
if exist "%USERPROFILE%\Desktop\MirrorDroid.lnk" exit /b 0
if defined OneDrive if exist "%OneDrive%\Desktop\MirrorDroid.lnk" exit /b 0
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\create_shortcut.ps1" -TargetPath "%SC_TARGET%" >nul 2>nul
exit /b 0

:FAIL
echo.
echo [ERROR] Penyiapan otomatis gagal. Pastikan koneksi internet aktif lalu coba lagi.
pause
exit /b 1
