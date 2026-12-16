@echo off
title MirrorDroid WebRTC Broadcaster
echo =======================================================
echo  MirrorDroid WebRTC Broadcaster & Remote Gateway
echo =======================================================
echo.

cd /d "%~dp0signaling"
start "MirrorDroid Signaling Server" node server.js

timeout /t 2 /nobreak >nul

cd /d "%~dp0desktop_sender"
start "MirrorDroid Desktop Screen Sender" "C:\Users\PROCOM\AppData\Local\Python\pythoncore-3.14-64\python.exe" sender.py --host 127.0.0.1:8080 --room mirrordroid_default

echo.
echo =======================================================
echo  Layanan MirrorDroid WebRTC Berhasil Dijalankan!
echo.
echo  Pilihan Menampilkan Layar Laptop di HP:
echo  1. Aplikasi Android Native (APK): Buka "MirrorDroid Mobile" di HP
echo     - Mode LAN: Masukkan Host 192.168.1.4:8080
echo     - Mode Google AI Studio: Login dengan API Key Gemini untuk remote
echo  2. Browser HP (PWA WebRTC): Buka http://192.168.1.4:8080
echo =======================================================
echo.
pause
