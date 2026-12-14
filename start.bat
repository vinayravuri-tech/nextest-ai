@echo off
echo ========================================
echo    NEXTEST AI - Starting Application
echo ========================================
echo.

REM Kill any existing processes on ports
echo Cleaning up ports...
for /f "tokens=5" %%a in ('netstat -aon ^| find ":3001" ^| find "LISTENING"') do taskkill /F /PID %%a 2>nul
for /f "tokens=5" %%a in ('netstat -aon ^| find ":5173" ^| find "LISTENING"') do taskkill /F /PID %%a 2>nul

echo.
echo Starting Backend Server...
start "NEXTEST Backend" cmd /k "cd backend && npm run dev"

echo Waiting for backend to initialize...
timeout /t 8 /nobreak >nul

echo.
echo Starting Frontend...
start "NEXTEST Frontend" cmd /k "cd frontend && npm run dev"

echo Waiting for frontend to initialize...
timeout /t 8 /nobreak >nul

echo.
echo ========================================
echo    Application Started Successfully!
echo ========================================
echo.
echo Backend:  http://localhost:3001
echo Frontend: http://localhost:5173
echo.
echo Opening browser...

start http://localhost:5173

echo.
echo Application is running!
echo Close this window to keep services running.
echo.
pause
