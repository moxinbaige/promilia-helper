@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "STARTRAIL_PY=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0runtime\python.exe" (
    set "STARTRAIL_PY=%~dp0runtime\python.exe"
    goto launch
)
if not exist "%STARTRAIL_PY%" (
    where py >nul 2>nul
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 goto failed
)
"%STARTRAIL_PY%" -c "import cv2,numpy,windows_capture; assert cv2.__version__ == '5.1.0'" >nul 2>nul
if errorlevel 1 (
    "%STARTRAIL_PY%" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto failed
)
:launch
for %%I in ("%STARTRAIL_PY%") do set "STARTRAIL_PYW=%%~dpIpythonw.exe"
if "%~1"=="" (
    start "" "%STARTRAIL_PYW%" "%~dp0gui.py"
    exit /b 0
)
"%STARTRAIL_PY%" -u run.py %*
exit /b %ERRORLEVEL%

:failed
echo Setup failed. See the error above. Python 3.10 or newer is required.
if "%~1"=="" pause
exit /b 1
