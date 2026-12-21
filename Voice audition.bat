@echo off
rem Hear the same Jarvis lines on today's voice and on the expressive one (Eleven v4 Turbo), and pick by ear.
rem Nothing in Jarvis changes. Uses about 1,500 characters of ElevenLabs credit. Let Jarvis finish talking first.
rem Timings are saved where Claude can read them: OneDrive ^> Documents ^> JarvisHub ^> reports ^> voice-audition.txt
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\JarvisCore\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%LOCALAPPDATA%\JarvisHub\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Jarvis is not set up on this laptop yet.
  pause
  exit /b 1
)
"%PY%" -m jarvis.voice.audition
pause
