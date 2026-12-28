@echo off
chcp 65001 >nul
title Walk Back In
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Please run install.bat in this folder first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m backend %*
if errorlevel 1 pause
