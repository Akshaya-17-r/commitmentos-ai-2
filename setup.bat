@echo off
REM CommitmentOS - one-time setup on Windows. Needs Python 3.11+ and Node.js 20+.
cd /d "%~dp0backend"
where python >nul 2>nul || (echo Python not found. Install it from https://www.python.org/downloads/ and tick "Add to PATH". & exit /b 1)
where npm >nul 2>nul || (echo Node.js not found. Install the LTS version from https://nodejs.org/ & exit /b 1)
if not exist .venv python -m venv .venv
call .venv\Scripts\python -m pip install --upgrade pip >nul
call .venv\Scripts\python -m pip install -r requirements-dev.txt || exit /b 1
call .venv\Scripts\python scripts\init_env.py || exit /b 1
cd /d "%~dp0frontend"
call npm install || exit /b 1
echo.
echo Setup done. Check MONGODB_URI in backend\.env, then run start.bat
