@echo off
title MirrorDroid Remote PC & Cloud Access
call "%~dp0Launch_MirrorDroid.bat" --remote-pc %*
exit /b %ERRORLEVEL%
