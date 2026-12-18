@echo off
rem Osprey Racing Pose Assistant. Double click this file.
if not exist "%~dp0python\pythonw.exe" (
  echo This folder is not unpacked properly.
  echo Right click the zip, choose Extract All, then open this file from the new folder.
  pause
  exit /b 1
)
start "" "%~dp0python\pythonw.exe" "%~dp0run_osprey_aero.py"
exit /b 0
