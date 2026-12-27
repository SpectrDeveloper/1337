@echo off
cd /d "%~dp0"
python -m poe_bot.gui --config config.json
if errorlevel 1 pause
