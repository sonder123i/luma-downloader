@echo off
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Missing project environment. See README.md.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -E -s -B -m link_downloader --next-ui
if errorlevel 1 (
    echo Luma could not start. See the error above.
    pause
    exit /b 1
)
