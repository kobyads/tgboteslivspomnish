@echo off
cd /d "%~dp0"
if exist "stories.local.json" (
    py -3 bot.py --stories stories.local.json run --web-admin %*
) else (
    py -3 bot.py run --web-admin %*
)
if errorlevel 1 pause
