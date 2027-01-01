@echo off
set "DST=%APPDATA%\ingetrazo\plugins\cymaroom"
if not exist "%DST%" mkdir "%DST%"
copy /y "%~dp0ingetrazo\cymaroom\*.py" "%DST%" >nul
if errorlevel 1 (
  echo Copy failed.
  pause
  exit /b
)
set "CYMAROOM=%~dp0"
powershell -NoProfile -Command "[IO.File]::WriteAllText($env:DST + '\cymaroom_path.txt', $env:CYMAROOM.TrimEnd('\'))"
rem The plugin had another name before 0.12. IngeTrazo would load both.
set "OLD=%APPDATA%\ingetrazo\plugins\kyma_acoustics"
if exist "%OLD%\__init__.py" (
  del /q "%OLD%\*.py" "%OLD%\kyma_path.txt" "%OLD%\kyma_errors.log" 2>nul
  rd /s /q "%OLD%\__pycache__" 2>nul
  rd "%OLD%" 2>nul
)
echo Installed. Restart IngeTrazo.
pause
