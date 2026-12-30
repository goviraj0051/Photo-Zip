@echo off
title Photo Batch 50MB Tool
cd /d "%~dp0"

python -c "import PIL" >nul 2>&1
if errorlevel 1 (
    echo Pillow package install panrom...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Pillow install fail aachu. Python and internet connection check pannunga.
        pause
        exit /b 1
    )
)

python photo_batch_50mb.py
echo.
pause
