@echo off
rem Echo check (hearing round 1): how much of his own voice does Jarvis still hear on this laptop, in this room,
rem through this speaker, and does he hear you over it? Close the Talk to Jarvis window and the hub's voice first.
rem About 30 seconds of prompts. Saves numbers only, never the recording:
rem   C:\Jarvis\logs\echo-check.txt  and  OneDrive ^> Documents ^> JarvisHub ^> reports ^> echo-check.txt
cd /d "%~dp0"
"%LOCALAPPDATA%\JarvisCore\venv\Scripts\python.exe" -m jarvis.voice.echo_check %*
pause
