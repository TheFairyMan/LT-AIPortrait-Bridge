@echo off
setlocal
cd /d "%~dp0"

echo === LT-AIPortrait-Bridge Debug Launcher ===

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found on your PATH.
    echo Please install Python 3.10+ from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

python -c "import PySide6, requests, PIL" >nul 2>nul
if errorlevel 1 (
    echo [INFO] One or more required libraries from requirements.txt are missing.
    set /p INSTALL_CHOICE="Install missing dependencies now using pip? (Y/N): "
    if /i "%INSTALL_CHOICE%"=="Y" (
        echo [INFO] Running: python -m pip install -r requirements.txt
        python -m pip install -r requirements.txt
        if errorlevel 1 (
            echo [ERROR] Failed to install dependencies. Please check the output above.
            pause
            exit /b 1
        )
    ) else (
        echo [INFO] Launch cancelled. Install manually with: python -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)

if not exist "logs" mkdir "logs"
for /f %%I in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "TS=%%I"
set "LOG_FILE=%CD%\logs\debug_%TS%.log"

echo [INFO] Starting LT-AIPortrait-Bridge with live output logging...
echo [INFO] Log file: "%LOG_FILE%"
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command "& { python -u main.py 2>&1 | Tee-Object -FilePath '%LOG_FILE%'; exit $LASTEXITCODE }"
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if not "%EXIT_CODE%"=="0" (
    echo [ERROR] LT-AIPortrait-Bridge crashed or exited with error code %EXIT_CODE%.
    echo [INFO] Full log saved to: "%LOG_FILE%"
    pause
    exit /b %EXIT_CODE%
) else (
    echo [OK] LT-AIPortrait-Bridge exited cleanly.
    echo [INFO] Log saved to: "%LOG_FILE%"
)
endlocal
