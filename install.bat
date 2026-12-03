@echo off
rem Kopiert die VFX-Versions-Skripte in Resolves Skriptordner (nur fuer diesen Windows-Benutzer).
rem Danach in Resolve: Workspace > Scripts > VFX Version ...
set "TARGET=%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility"
if not exist "%TARGET%" mkdir "%TARGET%"
copy /Y "%~dp0dist\Utility\VFX Version*.py" "%TARGET%\"
echo.
echo Installiert nach: %TARGET%
echo Resolve einmal neu starten, falls die Eintraege noch nicht im Menue stehen.
pause
