@echo off
chcp 65001 >nul
cd /d "%~dp0"
title OrderFlow

python --version >nul 2>&1
if errorlevel 1 (
  echo Python is not installed.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

echo Installing Flask...
python -m pip install --quiet --disable-pip-version-check flask
python -m flask --app app seed --demo

echo.
echo OrderFlow: http://localhost:5000   login: admin   password: orderflow2026
echo Close this window to stop the site.
start "" cmd /c "timeout /t 3 >nul & start http://localhost:5000"
python -m flask --app app run
pause
