@echo off
REM Checks every real connection (database, AI, Google, Jira, Slack, Teams, n8n) and saves backend\connection-report.json.
cd /d "%~dp0backend"
if not exist .env (echo Run setup.bat first. & exit /b 1)
.venv\Scripts\python -m scripts.check_connections
echo.
pause
