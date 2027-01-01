@echo off
rem Double-click this to collect No Man's Sky frigate model files for Harmonious DryDock.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0extract-nms-model-files.ps1" -Sets frigates
echo.
pause
