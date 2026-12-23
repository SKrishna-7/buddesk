@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 -m venv .venv || goto :fail
    ) else (
        where python >nul 2>nul
        if %errorlevel%==0 (
            python -m venv .venv || goto :fail
        ) else (
            echo Python 3.10+ was not found on PATH.
            goto :fail
        )
    )
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller || goto :fail

".venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "BudDesk" ^
    --icon "bud-desk.ico" ^
    --add-data "../VERSION;." ^
    --add-data "../artwork;artwork" ^
    --add-data "style.qss;." ^
    --add-data "bud-desk.svg;." ^
    --add-data "bud-desk.ico;." ^
    bud_desk_win.py || goto :fail

echo.
echo Built dist\BudDesk.exe
pause
exit /b 0

:fail
echo Build failed.
pause
exit /b 1
