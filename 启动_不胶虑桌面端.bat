@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import PIL, piexif, requests" >nul 2>&1
    if not errorlevel 1 (
        start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py"
        exit /b 0
    )
)

if exist "D:\ComfyUI\ComfyUI-aki-v1.6\python\python.exe" (
    "D:\ComfyUI\ComfyUI-aki-v1.6\python\python.exe" -c "import PIL, piexif, requests" >nul 2>&1
    if not errorlevel 1 (
        start "" "D:\ComfyUI\ComfyUI-aki-v1.6\python\pythonw.exe" "%~dp0app.py"
        exit /b 0
    )
)

where python.exe >nul 2>&1
if not errorlevel 1 (
    python.exe -c "import PIL, piexif, requests" >nul 2>&1
    if not errorlevel 1 (
        start "" pythonw.exe "%~dp0app.py"
        exit /b 0
    )
)

echo [RollEase Desktop] Missing Python dependencies: Pillow, piexif, requests.
echo Please run in this folder:
echo   python -m venv .venv
echo   .venv\Scripts\pip install -r requirements.txt
pause
