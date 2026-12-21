@echo off
rem What Bluetooth speakers and headphones Jarvis can see on this laptop, saved where Claude can read it
rem (OneDrive ^> Documents ^> JarvisHub ^> reports ^> bluetooth-check.txt). Switch the speaker on first.
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\JarvisCore\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%LOCALAPPDATA%\JarvisHub\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Jarvis is not set up on this laptop yet.
  pause
  exit /b 1
)
"%PY%" -m jarvis.reach.bluetooth check
pause
