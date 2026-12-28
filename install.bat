@echo off
rem Needs internet once. Everything is installed inside this folder.
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv || goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
set "NODE_DIR=%~dp0.venv\Lib\site-packages\nodejs_wheel"
set "PATH=%NODE_DIR%;%PATH%"
cd frontend
node "%NODE_DIR%\lib\node_modules\npm\bin\npm-cli.js" ci --no-audit --no-fund || goto failed
node node_modules\vite\bin\vite.js build || goto failed
echo.
echo OK
pause
exit /b 0
:failed
echo.
echo FAILED - please check that Python 3.11 or newer is installed and the internet works.
echo If it still fails, copy the text above into an issue on GitHub.
pause
exit /b 1
