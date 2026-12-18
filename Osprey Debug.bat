@echo off
rem Same as the main launcher but keeps a window open and prints errors.
"%~dp0python\python.exe" "%~dp0run_osprey_aero.py" --anyway
echo.
echo The program has stopped.
pause
