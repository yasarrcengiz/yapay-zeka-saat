@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0AI_WATCH_BASLAT.ps1"
if errorlevel 1 (
    echo.
    echo AI-WATCH baslatilamadi. Yukaridaki hata mesajini kontrol et.
    pause
)
