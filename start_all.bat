@echo off
cd /d "%~dp0"
echo Starting GPU Sales Copilot (Web Dashboard + Telegram Bot)...
start "GPU Sales Copilot - Telegram Bot" cmd /k ""%~dp0.venv\Scripts\python.exe" "%~dp0telegram_bot.py""
".venv\Scripts\python.exe" -m streamlit run app.py
pause
