@echo off
taskkill /F /IM MirrorDroid.exe 2>nul
start "" "%~dp0dist\MirrorDroid\MirrorDroid.exe"
exit
