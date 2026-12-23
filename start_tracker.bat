@echo off
cd /d "%~dp0"
echo Starting Simple GPUaaS Client & Follow-Up Tracker...
".venv\Scripts\python.exe" -m streamlit run tracker.py --server.port 8503
pause
