@echo off
rem Listen for Jarvis (v0.40.0): a small listener that runs without a window, so "hey Jarvis" works while the hub is
rem closed. It hears only his name, on this laptop; nothing is recorded or sent. Saying it opens the hub.
rem Running this starts it now and at every sign-in, with an icon among the taskbar's hidden icons (the up arrow)
rem to switch it on and off. "Stop listening for Jarvis.bat" removes it altogether.
cd /d "%~dp0"
title Listen for Jarvis
set "VENV=%LOCALAPPDATA%\JarvisCore\venv"
if not exist "%VENV%\Scripts\pythonw.exe" set "VENV=%LOCALAPPDATA%\JarvisHub\venv"
if not exist "%VENV%\Scripts\pythonw.exe" goto :missing
set "PYW=%VENV%\Scripts\pythonw.exe"
rem one listener at a time: stop the one already running (an older version has no icon)
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*jarvis.voice.listener*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>nul
rem the taskbar icon needs one small package
"%VENV%\Scripts\python.exe" -c "import pystray" >nul 2>nul
if errorlevel 1 (
  echo Adding the taskbar icon, one moment...
  "%VENV%\Scripts\python.exe" -m pip install --quiet pystray
)
set "LAUNCH=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Jarvis listener.bat"
> "%LAUNCH%" echo @echo off
>> "%LAUNCH%" echo cd /d "%~dp0"
>> "%LAUNCH%" echo start "" "%PYW%" -m jarvis.voice.listener
start "" "%PYW%" -m jarvis.voice.listener
echo Jarvis now listens for "hey Jarvis" in the background, also after a restart.
echo.
echo  - His icon is among the hidden icons on the taskbar (the up arrow by the clock).
echo    Click it to switch background listening off or on. Right-click for the menu.
echo    Drag it onto the taskbar if you want it always in view.
echo  - Hub closed: say "hey Jarvis". The hub opens and chimes when he is ready.
echo  - Hub open: nothing changes. The listener stays off the microphone.
echo  - It hears only his name, on this laptop. Nothing is recorded or sent.
echo  - Its notes (times and scores only) are in C:\Jarvis\logs\listener.log
echo.
echo To remove it altogether: "Stop listening for Jarvis.bat".
pause
exit /b 0
:missing
echo Jarvis is not set up on this laptop yet. Run "Run Jarvis on this laptop.bat" first.
pause
exit /b 1
