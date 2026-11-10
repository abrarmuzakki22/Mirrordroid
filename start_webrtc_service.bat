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
start "MirrorDroid Desktop Screen Sender" "C:\Users\PROCOM\AppData\Local\Python\pythoncore-3.14-64\python.exe" sender.py --signaling-url ws://127.0.0.1:8080/v1/signaling --session-id mirrordroid_default --token dev_desktop_token --permission control

echo.
echo =======================================================
echo  Layanan MirrorDroid WebRTC Berhasil Dijalankan!
echo.
echo  Pilihan Menampilkan Layar Laptop di HP:
echo  1. Aplikasi Android Native (Flutter): Buka "MirrorDroid Mobile" di HP
echo     - Mode Otomatis Google: Login akun Google sama -> Pilih Laptop
echo     - Mode Lokal Dev: Masukkan Host http://<IP_LAPTOP>:8080
echo  2. Browser HP (PWA WebRTC): Buka http://<IP_LAPTOP>:8080
echo =======================================================
echo.
pause
