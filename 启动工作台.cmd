@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 goto failed
python -c "import site; site.addsitedir(r'.workbench\deps'); import pyJianYingDraft, win32gui; from PIL import ImageGrab" >nul 2>&1
if errorlevel 1 (
    python -m pip install --disable-pip-version-check --no-input --target ".workbench\deps" -r requirements.txt
    if errorlevel 1 goto failed
)
where pythonw >nul 2>&1
if not errorlevel 1 (
    start "" pythonw.exe -X utf8 -m workbench
    exit /b 0
)
python -X utf8 -m workbench
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1
