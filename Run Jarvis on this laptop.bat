@echo off
rem Run Jarvis on this laptop by itself (v0.19.0): its own core, voice and tools. No other laptop is needed.
rem Safe to run again: the second time it only checks and switches this laptop's hub back to its own Jarvis.
cd /d "%~dp0"
title Run Jarvis on this laptop
set "VENV=%LOCALAPPDATA%\JarvisCore\venv"
set "JARVIS_NO_PAUSE=1"
set "JARVIS_SKIP_TALK_CHECK=1"
echo This sets Jarvis up to run on this laptop alone.
echo The first time takes 5 to 15 minutes (it downloads the speech model, about 460 MB).
echo.
set "PY="
for %%V in (3.13 3.12) do if not defined PY (py -%%V -c "" >nul 2>nul && set "PY=py -%%V")
if not defined PY (
  echo Getting Python 3.13 for Jarvis ^(your other Python stays as it is^)...
  py install 3.13
  py -3.13 -c "" >nul 2>nul && set "PY=py -3.13"
)
if not defined PY (
  echo Could not find or install Python 3.13.
  goto :fail
)
if not exist "%VENV%\Scripts\python.exe" (%PY% -m venv "%VENV%" || goto :fail)
rem remember the other laptop's Jarvis, so "Use the other laptop's Jarvis.bat" can go back to it
set "REMOTE=0"
if defined JARVIS_CORE_URL (echo %JARVIS_CORE_URL% | findstr /i "127.0.0.1 localhost" >nul || set "REMOTE=1")
if "%REMOTE%"=="1" setx JARVIS_REMOTE_CORE_URL "%JARVIS_CORE_URL%" >nul
if "%REMOTE%"=="1" setx JARVIS_REMOTE_CORE_SESSION "%JARVIS_CORE_SESSION%" >nul
rem v0.42.1: keep this laptop's pairing when it already has one. A fresh pairing on every run turned away
rem whatever was still running with the old one (the background listener, and the hub it opens: "offline").
if "%REMOTE%"=="1" set "JARVIS_CORE_SESSION="
set "JARVIS_CORE_URL="
call setup-core.bat || goto :fail
rem pair again only if the core no longer knows this pairing
set "PAIRCODE="
if defined JARVIS_CORE_SESSION for /f %%C in ('curl.exe -s -o nul -m 5 -w "%%{http_code}" -H "X-Jarvis-Session: %JARVIS_CORE_SESSION%" http://127.0.0.1:8770/api/state 2^>nul') do set "PAIRCODE=%%C"
if "%PAIRCODE%"=="401" for /f "usebackq delims=" %%T in (`"%VENV%\Scripts\python.exe" -m jarvis.core --pair laptop-b`) do setx JARVIS_CORE_SESSION "%%T" >nul
if "%PAIRCODE%"=="401" setx JARVIS_CORE_URL "http://127.0.0.1:8770" >nul
for /f "tokens=2,*" %%A in ('reg query HKCU\Environment /v JARVIS_CORE_SESSION 2^>nul ^| findstr /i JARVIS_CORE_SESSION') do set "JARVIS_CORE_SESSION=%%B"
set "JARVIS_CORE_URL=http://127.0.0.1:8770"
call setup-voice.bat || goto :fail
call setup-tools.bat || goto :fail
rem v0.41.2: if he has the background listener switched on (Listen for Jarvis.bat), make sure it is running now.
rem Windows starts it at sign-in; this brings it and its taskbar icon back if that did not happen.
if exist "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Jarvis listener.bat" call :listener
echo.
echo ============================================================
echo Jarvis now runs on this laptop by itself.
echo.
echo 1. Close Jarvis Hub if it is open, then open it again.
echo 2. In the hub: Controls, then Keys. Paste your keys there
echo    (Anthropic, ElevenLabs, Composio). They stay on this laptop.
echo 3. Say "hey Jarvis".
echo.
echo This laptop's Jarvis has its own memory and settings.
echo To go back to the other laptop's Jarvis: "Use the other laptop's Jarvis.bat".
echo ============================================================
pause
exit /b 0
:listener
set "LV=%LOCALAPPDATA%\JarvisCore\venv"
if not exist "%LV%\Scripts\pythonw.exe" set "LV=%LOCALAPPDATA%\JarvisHub\venv"
if exist "%LV%\Scripts\pythonw.exe" start "" "%LV%\Scripts\pythonw.exe" -m jarvis.voice.listener
exit /b 0
:fail
echo.
echo It did not finish. The messages above say why. Nothing was removed.
pause
exit /b 1
