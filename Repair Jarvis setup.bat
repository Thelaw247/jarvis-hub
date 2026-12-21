@echo off
rem Installs Jarvis's packages again from scratch (voice, tools), then starts Jarvis on this laptop.
rem Use it if Jarvis says a part isn't installed, or after Claude says the packages changed.
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\JarvisCore\venv"
if exist "%VENV%\jarvis-deps-1.ok" del "%VENV%\jarvis-deps-1.ok"
call "Run Jarvis on this laptop.bat"
