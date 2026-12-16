@echo off
title Install MirrorDroid Mobile APK to Phone
echo =======================================================
echo  Installing MirrorDroid Mobile APK to Android Phone
echo =======================================================
echo.

set ADB="%~dp0tools\platform-tools\adb.exe"
set APK="%~dp0MirrorDroidMobile.apk"

echo [*] Scanning for connected ADB devices...
%ADB% devices

echo.
echo [*] Installing %APK% ...
%ADB% install -r %APK%

if %ERRORLEVEL% equ 0 (
    echo.
    echo =======================================================
    echo  [SUCCESS] APK Berhasil Terpasang di HP Anda!
    echo  Buka aplikasi "MirrorDroid Mobile" di daftar aplikasi HP.
    echo =======================================================
) else (
    echo.
    echo [!] Gagal memasang APK secara otomatis.
    echo     Pastikan USB Debugging aktif di HP, atau salin file
    echo     "MirrorDroidMobile.apk" langsung ke memori HP Anda.
)

echo.
pause

