@echo off
rem Builds CymaRoom.exe on this computer, and the installer if Inno Setup 6 is installed (jrsoftware.org).
cd /d "%~dp0.."
py -3 -m venv build\venv
if errorlevel 1 goto bad
call build\venv\Scripts\activate.bat
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto bad
python -m PyInstaller packaging\cymaroom.spec --noconfirm
if errorlevel 1 goto bad
python tests\smoke.py dist\CymaRoom
if errorlevel 1 goto bad
for /f %%v in ('python -c "import cymaroom; print(cymaroom.VERSION)"') do set "V=%%v"
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo The program is in dist\CymaRoom. For an installer, install Inno Setup 6 and run this file again.
  pause
  exit /b
)
"%ISCC%" /DVersion=%V% packaging\installer.iss
if errorlevel 1 goto bad
echo The installer is in the folder dist.
pause
exit /b
:bad
echo The build stopped with an error. See the messages above.
pause
exit /b 1
