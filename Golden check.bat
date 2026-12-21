@echo off
rem Golden check (v0.51.0): does Jarvis act instead of asking, on the right screen, using what he knows?
rem Puts both brains (quick = Haiku 5.5, deep = Sonnet 5.5) through a handful of scenes, three times each.
rem No tool actually runs: nothing is opened, moved or changed. Costs a few cents. Takes under a minute.
rem Result (numbers and scene names only): C:\Jarvis\logs\golden-scenes.txt
cd /d "%~dp0"
"%LOCALAPPDATA%\JarvisCore\venv\Scripts\python.exe" tools\eval_routing.py --golden --no-pick %*
pause
