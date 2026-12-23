@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY=py -3"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PY=python"
    ) else (
        echo Python 3.10+ was not found on PATH.
        echo Install it from https://www.python.org/downloads/windows/ and check "Add python.exe to PATH".
        pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PY% -m venv .venv || goto :fail
)

".venv\Scripts\python.exe" -c "import PySide6, comtypes; from pycaw.api.policyconfig import IPolicyConfig" >nul 2>nul
if %errorlevel% neq 0 (
    echo Installing Bud Desk dependencies...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :fail
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "%~dp0bud_desk_win.py"
) else (
    ".venv\Scripts\python.exe" "%~dp0bud_desk_win.py"
)
exit /b 0

:fail
echo Setup failed.
pause
exit /b 1
