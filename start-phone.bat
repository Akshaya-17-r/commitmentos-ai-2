@echo off
REM Phone mode: the API plus the built website over HTTPS on your Wi-Fi (port 5174),
REM so a phone on the same Wi-Fi can open CommitmentOS and add it to its home screen.
REM Anyone on the same Wi-Fi can reach the sign-in page while this runs. Close both windows to stop.
cd /d "%~dp0"
if not exist backend\.env (echo Run setup.bat first. & exit /b 1)
start "CommitmentOS API" cmd /k "cd /d %~dp0backend && .venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
start "CommitmentOS Phone" cmd /k "cd /d %~dp0frontend && set "COS_PHONE=1" && npm run phone"
echo.
echo When the Phone window shows "Network: https://192.168.x.x:5174", open that address on your phone.
echo The phone warns once that the certificate isn't trusted: it was made on this computer. Continue to the site.
