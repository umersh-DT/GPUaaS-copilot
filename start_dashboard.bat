@echo off
cd /d "%~dp0"
echo Starting GPU Sales Copilot Web Dashboard...
".venv\Scripts\python.exe" -m streamlit run app.py
pause
