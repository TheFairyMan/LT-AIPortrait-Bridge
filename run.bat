@echo off
setlocal
cd /d "%~dp0"

echo === AIPortrait-Bridge Launcher ===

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

echo [INFO] Starting AIPortrait-Bridge...
python main.py
if errorlevel 1 (
    echo [ERROR] AIPortrait-Bridge exited with an error code (%errorlevel%).
    pause
    exit /b %errorlevel%
)
endlocal
