@echo off
rem Abfahrtstafel starten: Doppelklick genügt.
rem Startet den Server (inkl. NFC-Kartenleser) und öffnet die Tafel im Browser.
rem Mit Testdaten ohne Internet: start.bat --demo
chcp 65001 >nul
cd /d "%~dp0"
title Abfahrtstafel
set PY=python
where py >nul 2>nul && set PY=py
%PY% --version >nul 2>nul || (
  echo Python ist nicht installiert. Bitte von https://www.python.org/downloads/ installieren
  echo und dabei "Add python.exe to PATH" ankreuzen.
  pause
  exit /b 1
)
%PY% server.py --open %*
echo.
echo Die Tafel wurde beendet.
pause
