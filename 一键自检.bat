@echo off
chcp 65001 >nul 2>nul
cd /d "%~dp0"
set "PY="
if defined DAYZ_CONSOLE_PYTHON if exist "%DAYZ_CONSOLE_PYTHON%" set "PY=%DAYZ_CONSOLE_PYTHON%"
if not defined PY if exist "C:\Users\10498\.workbuddy\binaries\python\versions\3.13.12\python.exe" set "PY=C:\Users\10498\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not defined PY set "PY=python"
echo Python: %PY%
"%PY%" tools\dev_suite.py %*
echo.
pause
