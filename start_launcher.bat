@echo off
title EkoCode Terminal Agent
cd /d "%~dp0"

where python >nul 2>&1
if %errorlevel%==0 (
    python ekocode.py
    goto :end
)

where py >nul 2>&1
if %errorlevel%==0 (
    py -3 ekocode.py
    goto :end
)

echo Python 3 was not found in PATH.
echo Download Python 3 from https://www.python.org/downloads/ and check "Add Python to PATH".
pause
exit /b 1

:end
if %errorlevel% neq 0 (
    echo.
    pause
)
