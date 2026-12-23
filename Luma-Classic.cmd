@echo off
rem Classic five-page QWidget entry (fallback); the default Luma.cmd opens the workbench.
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Missing project environment. See README.md.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -E -s -B -m link_downloader --classic
if errorlevel 1 (
    echo Luma classic interface could not start. See the error above.
    pause
    exit /b 1
)
