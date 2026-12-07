@echo off
rem Starts KeyForge with whatever Python is installed (no console window).
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0KeyForge.pyw" & exit /b)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0KeyForge.pyw" & exit /b)
echo Python 3 isn't installed.
echo Get it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then run Setup.bat.
pause
