@echo off
cd /d "%~dp0"
echo Verifying AI Engine model...
python verify_model.py
if %ERRORLEVEL% neq 0 exit /b 1
echo.
echo Model verification passed.
