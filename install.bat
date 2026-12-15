@echo off
rem Copies the VFX scripts into Resolve's script folder (for this Windows user only).
rem Workspace > Scripts > VFX Panel, all others under Workspace > Scripts > VFX.
set "TARGET=%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility"
if not exist "%TARGET%\VFX" mkdir "%TARGET%\VFX"
rem remove old scripts directly in Utility (before the VFX subfolder), the panel stays
for %%F in ("%TARGET%\VFX *.py") do if /I not "%%~nxF"=="VFX Panel.py" del "%%F"
rem remove old names in the VFX subfolder (German names before 15.12.2026, Build Track)
del /Q "%TARGET%\VFX\*.py" 2>nul
copy /Y "%~dp0dist\Utility\VFX Panel.py" "%TARGET%\"
copy /Y "%~dp0dist\Utility\VFX\*.py" "%TARGET%\VFX\"
echo.
echo Installed to: %TARGET%
echo Restart Resolve once if the entries do not show up in the menu yet.
pause
