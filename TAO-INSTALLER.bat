@echo off
title AudioLink - tao bo cai
cd /d "%~dp0"
where python >nul 2>nul || goto nopy
python tools\build.py
if errorlevel 1 goto fail
start "" explorer Output
pause
exit /b 0

:nopy
echo Chua cai Python. Tai o python.org, luc cai nho tick "Add python.exe to PATH".
pause
exit /b 1

:fail
echo.
echo Chua xong. Chup man hinh nay gui lai de sua.
pause
exit /b 1
