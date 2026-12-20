@echo off
setlocal
title EkoCode Terminal Agent
cd /d "%~dp0"

set "ENTRYPOINT=ekocode_1.py"
if not exist "%ENTRYPOINT%" (
    echo Could not find "%ENTRYPOINT%" in the launcher directory.
    echo Re-download the repository and keep the launcher next to the Python script.
    pause
    exit /b 1
)

where python >nul 2>&1
if not errorlevel 1 (
    python "%ENTRYPOINT%"
    goto :end
)

where py >nul 2>&1
if not errorlevel 1 (
    py -3 "%ENTRYPOINT%"
    goto :end
)

echo Python 3 was not found in PATH.
echo Download Python 3 from https://www.python.org/downloads/ and check "Add Python to PATH".
pause
exit /b 1

:end
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo.
    pause
)
exit /b %EXIT_CODE%
