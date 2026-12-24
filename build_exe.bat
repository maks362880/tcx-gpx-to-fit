@echo off
setlocal
cd /d "%~dp0"
title FitConverter - EXE build

echo [1/4] Checking Python...
py -3 --version >nul 2>&1
if %errorlevel%==0 (
    set "PYTHON=py -3"
) else (
    set "PYTHON=python"
)
%PYTHON% --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python 3 was not found.
    echo Install Python from https://python.org and enable "Add Python to PATH".
    goto :failed
)

if not exist "tcx2fit_gui.py" (
    echo ERROR: tcx2fit_gui.py was not found next to this BAT file.
    goto :failed
)
if not exist "requirements.txt" (
    echo ERROR: requirements.txt was not found next to this BAT file.
    goto :failed
)

echo [2/4] Preparing the isolated build environment...
if not exist ".venv-build\Scripts\python.exe" (
    %PYTHON% -m venv ".venv-build"
    if errorlevel 1 goto :failed
)
set "BUILD_PYTHON=.venv-build\Scripts\python.exe"

echo [3/4] Installing dependencies and PyInstaller...
"%BUILD_PYTHON%" -m pip install --disable-pip-version-check -r "requirements.txt" "pyinstaller>=6,<7"
if errorlevel 1 goto :failed

echo [4/4] Building dist\FitConverter.exe...
"%BUILD_PYTHON%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "FitConverter" ^
    --collect-all customtkinter ^
    --collect-all fit_tool ^
    "tcx2fit_gui.py"
if errorlevel 1 goto :failed

if not exist "dist\FitConverter.exe" (
    echo ERROR: The build finished without creating dist\FitConverter.exe.
    goto :failed
)

echo.
echo SUCCESS: %CD%\dist\FitConverter.exe
echo You can copy this EXE to another folder and run it without installing Python.
pause
exit /b 0

:failed
echo.
echo BUILD FAILED. Review the messages above.
pause
exit /b 1
