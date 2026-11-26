@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "WORKBENCH_PYTHON=python"
py -3.11 -c "import sys" >nul 2>&1
if not errorlevel 1 set "WORKBENCH_PYTHON=py -3.11"
%WORKBENCH_PYTHON% -c "import sys" >nul 2>&1
if errorlevel 1 goto python_missing
%WORKBENCH_PYTHON% -X utf8 -m workbench.bootstrap --web %*
if errorlevel 1 goto failed
exit /b 0
:python_missing
echo Install Python 3.11 for Windows and add it to PATH.
:failed
pause
exit /b 1
