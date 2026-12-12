@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0capture-perfetto-config-20s.ps1" %*
pause
