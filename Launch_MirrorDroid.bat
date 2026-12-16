@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if exist "%~dp0dist\MirrorDroid\MirrorDroid.exe" (
    start "" "%~dp0dist\MirrorDroid\MirrorDroid.exe" %*
    exit /b 0
)

if exist "%~dp0MirrorDroid.exe" (
    start "" "%~dp0MirrorDroid.exe" %*
    exit /b 0
)

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0mirrordroid_view.py" %*
    exit /b 0
)

echo ============================================================
echo   MirrorDroid - Penyiapan Otomatis Pertama Kali
echo   Tidak perlu setup manual. Mohon tunggu sebentar...
echo ============================================================
echo.

where uv >nul 2>nul
if %ERRORLEVEL% EQU 0 goto :USE_UV

where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    py -3.12 --version >nul 2>nul
    if %ERRORLEVEL% EQU 0 (
        echo [1/2] Membuat environment Python 3.12 lokal ^(.venv^)...
        py -3.12 -m venv "%~dp0.venv"
        if exist "%~dp0.venv\Scripts\python.exe" goto :PIP_INSTALL
    )
    echo [1/2] Membuat environment Python lokal ^(.venv^)...
    py -3 -m venv "%~dp0.venv"
    if exist "%~dp0.venv\Scripts\python.exe" goto :PIP_INSTALL
)

where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    echo [1/2] Membuat environment Python lokal ^(.venv^)...
    python -m venv "%~dp0.venv"
    if exist "%~dp0.venv\Scripts\python.exe" goto :PIP_INSTALL
)

:BOOTSTRAP_UV
echo [1/2] Menyiapkan runtime Python 3.12 otomatis ^(uv^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
set "PATH=%USERPROFILE%\.local\bin;%LocalAppData%\Programs\uv;%PATH%"

:USE_UV
echo [1/2] Menyiapkan Python 3.12 dan dependensi MirrorDroid...
uv venv "%~dp0.venv" --python 3.12 --clear
if %ERRORLEVEL% NEQ 0 goto :FAIL
uv pip install --python "%~dp0.venv\Scripts\python.exe" -r "%~dp0requirements.txt"
if %ERRORLEVEL% NEQ 0 goto :FAIL
goto :LAUNCH_VENV

:PIP_INSTALL
echo [2/2] Menginstal dependensi MirrorDroid...
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if %ERRORLEVEL% NEQ 0 (
    echo [INFO] Pip gagal pada versi Python ini, beralih ke runtime Python 3.12 otomatis...
    goto :BOOTSTRAP_UV
)

:LAUNCH_VENV
echo.
echo [OK] Penyiapan selesai! Membuka MirrorDroid...
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0mirrordroid_view.py" %*
exit /b 0

:FAIL
echo.
echo [ERROR] Penyiapan otomatis gagal. Pastikan koneksi internet aktif lalu coba lagi.
pause
exit /b 1
