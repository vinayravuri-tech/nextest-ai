@echo off
title NEXTEST AI - Portal Launcher
REM Use drive+path and remove trailing backslash so paths like ...\project' work
set "LAUNCH_DIR=%~dp0"
if "%LAUNCH_DIR:~-1%"=="\" set "LAUNCH_DIR=%LAUNCH_DIR:~0,-1%"
cd /d "%LAUNCH_DIR%"

echo.
echo  ============================================================
echo    NEXTEST AI - Connected Portal
echo  ============================================================
echo.

REM Ensure Docker is running (Rancher Desktop)
docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running. Start Rancher Desktop first, then run this script again.
    echo.
    echo If Rancher Desktop is installed, you can start it from the Start menu
    echo or run: rdctl start
    echo.
    pause
    exit /b 1
)
echo Docker (Rancher) is running.

echo Starting full stack (Postgres, Redis, AI Engine, Backend, Frontend)...
docker compose -f "%LAUNCH_DIR%\docker-compose.yml" up -d --build
if errorlevel 1 (
    echo Failed to start containers.
    echo.
    echo Open manually:  http://localhost:5174
    pause
    exit /b 1
)

echo.
echo Waiting for frontend (up to 90 seconds)...
set /a count=0
:wait_loop
timeout /t 3 /nobreak >nul
set /a count+=1
curl.exe -s -f -m 5 http://localhost:5174/ >nul 2>&1
if not errorlevel 1 goto open_portal
if %count% geq 30 (
    echo Frontend taking longer. Opening browser anyway...
    goto open_portal
)
goto wait_loop

:open_portal
echo.
echo  ============================================================
echo    PORTAL URL (open in your browser)
echo  ============================================================
echo.
echo      http://localhost:5174
echo.
echo  ============================================================
echo.
echo  Opening browser...
start http://localhost:5174
if errorlevel 1 (
    echo  Could not start browser automatically.
    echo  Copy and paste this URL into your browser:
    echo  http://localhost:5174
) else (
    echo  Browser should open shortly.
)
echo.
echo  Backend API:  http://localhost:3001/api
echo  AI Engine:    http://localhost:8000
echo.
echo  Close this window to keep services running.
echo.
pause
