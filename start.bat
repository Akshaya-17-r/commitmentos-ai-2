@echo off
REM Starts the API (port 8000) and the website (port 5173) in two windows.
cd /d "%~dp0"
if not exist backend\.env (echo Run setup.bat first. & exit /b 1)
start "CommitmentOS API" cmd /k "cd /d %~dp0backend && .venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
start "CommitmentOS Web" cmd /k "cd /d %~dp0frontend && npm run dev"
timeout /t 5 >nul
start http://localhost:5173
