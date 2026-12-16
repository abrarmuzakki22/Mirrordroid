@echo off
title MirrorDroid Remote PC & Cloud Access
cd /d "%~dp0"
if exist "dist\MirrorDroid\MirrorDroid.exe" (
    start "" "dist\MirrorDroid\MirrorDroid.exe" --remote-pc
) else (
    py mirrordroid_view.py --remote-pc
)
exit

