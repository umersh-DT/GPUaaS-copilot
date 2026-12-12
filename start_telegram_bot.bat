@echo off
cd /d "%~dp0"
echo Starting GPU Sales Copilot Telegram Bot...
".venv\Scripts\python.exe" telegram_bot.py
pause
