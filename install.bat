@echo off
rem Kopiert die VFX-Skripte in Resolves Skriptordner (nur fuer diesen Windows-Benutzer).
rem Workspace > Scripts > VFX Panel, alle anderen unter Workspace > Scripts > VFX.
set "TARGET=%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility"
if not exist "%TARGET%\VFX" mkdir "%TARGET%\VFX"
rem alte Skripte direkt in Utility (vor dem Unterordner VFX) entfernen, das Panel bleibt
for %%F in ("%TARGET%\VFX *.py") do if /I not "%%~nxF"=="VFX Panel.py" del "%%F"
rem Build Track heisst seit 15.12.2026 Import
if exist "%TARGET%\VFX\Build Track.py" del "%TARGET%\VFX\Build Track.py"
copy /Y "%~dp0dist\Utility\VFX Panel.py" "%TARGET%\"
copy /Y "%~dp0dist\Utility\VFX\*.py" "%TARGET%\VFX\"
echo.
echo Installiert nach: %TARGET%
echo Resolve einmal neu starten, falls die Eintraege noch nicht im Menue stehen.
pause
