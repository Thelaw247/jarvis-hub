@echo off
rem Stops the background listener (Listen for Jarvis.bat) and takes it out of Windows start-up.
title Stop listening for Jarvis
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Jarvis listener.bat" >nul 2>nul
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*jarvis.voice.listener*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo The background listener is stopped and no longer starts with Windows.
echo Jarvis still hears "hey Jarvis" whenever the hub is open.
pause
