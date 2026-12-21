@echo off
rem Round two of the voice audition: the voice Jarvis has now, and three quicker, drier readings of the same lines.
rem Nothing in Jarvis changes. Uses about 1,500 characters of ElevenLabs credit. Let Jarvis finish talking first.
rem Results are saved where Claude can read them: JarvisHub ^> reports ^> voice-audition-pace.txt
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\JarvisCore\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%LOCALAPPDATA%\JarvisHub\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Jarvis is not set up on this laptop yet.
  pause
  exit /b 1
)
"%PY%" -m jarvis.voice.audition --pace
pause
