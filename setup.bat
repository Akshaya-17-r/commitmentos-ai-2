@echo off
REM CommitmentOS v3 - one-time setup on Windows. Needs Python 3.11+ and Node.js 20+.
cd /d "%~dp0backend"
where python >nul 2>nul || (echo Python not found. Install it from https://www.python.org/downloads/ and tick "Add to PATH". & exit /b 1)
where npm >nul 2>nul || (echo Node.js not found. Install the LTS version from https://nodejs.org/ & exit /b 1)
if not exist .venv python -m venv .venv
call .venv\Scripts\python -m pip install --upgrade pip >nul
call .venv\Scripts\python -m pip install -r requirements-dev.txt || exit /b 1
if not exist .env (
  copy .env.example .env >nul
  .venv\Scripts\python -c "import secrets,re,pathlib;p=pathlib.Path('.env');p.write_text(re.sub(r'(?m)^JWT_SECRET=.*$','JWT_SECRET='+secrets.token_urlsafe(48),p.read_text()))"
  echo Created backend\.env with a new random JWT_SECRET.
)
cd /d "%~dp0frontend"
call npm install || exit /b 1
echo.
echo Setup done. Check MONGODB_URI in backend\.env, then run start.bat
