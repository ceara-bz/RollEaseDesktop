@echo off
setlocal
cd /d "%~dp0"

set "CHECK=import PIL, piexif, requests, numpy, qrcode, tkintermapview"

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 (
        start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py"
        exit /b 0
    )
)

where python.exe >nul 2>&1
if not errorlevel 1 (
    python.exe -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 (
        start "" pythonw.exe "%~dp0app.py"
        exit /b 0
    )
)

echo [RollEase Desktop] Missing Python or dependencies: Pillow, piexif, requests, numpy, qrcode, tkintermapview.
echo Please run in this folder:
echo   python -m venv .venv
echo   .venv\Scripts\pip install -r requirements.txt
echo   .venv\Scripts\python app.py
pause
