@echo off
rem Teach Jarvis your wake word: you say "hey Jarvis" 50 times in five short rounds (normal, quiet, loud, further
rem away, offhand), then "Jarvis" ten times, then let a video play for 30 seconds. About four minutes. After it,
rem "hey Jarvis" has to be in your voice to wake him. Close the Jarvis window first.
rem The recordings stay on this laptop (C:\Jarvis\voice\wake-training). To go back to how it was:
rem   "Teach Jarvis your wake word.bat" --off
cd /d "%~dp0"
"%LOCALAPPDATA%\JarvisCore\venv\Scripts\python.exe" -m jarvis.voice.wake_train %*
pause
