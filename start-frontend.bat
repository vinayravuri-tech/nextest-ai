@echo off
echo ========================================
echo    NEXTEST - Starting Frontend Only
echo ========================================
echo.

REM Kill existing frontend dev server (Vite default port)
echo Cleaning up port 5173...
for /f "tokens=5" %%a in ('netstat -aon ^| find ":5173" ^| find "LISTENING"') do taskkill /F /PID %%a 2>nul

echo.
echo Starting Frontend (React + Vite)...
start "NEXTEST Frontend" cmd /k "cd /d \"%~dp0frontend\" && npm run dev"

echo Waiting for frontend...
timeout /t 4 /nobreak >nul

echo.
echo Opening http://localhost:5173 ...
start http://localhost:5173

echo.
pause

