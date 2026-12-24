@echo off
chcp 65001 >nul 2>nul
cd /d "%~dp0"
title DayZ Server Console v2

rem 优先用环境变量指定的解释器
set "PY="
if defined DAYZ_CONSOLE_PYTHON if exist "%DAYZ_CONSOLE_PYTHON%" set "PY=%DAYZ_CONSOLE_PYTHON%"

rem 已装好 PySide6 的 WorkBuddy Python 3.13
if not defined PY if exist "C:\Users\10498\.workbuddy\binaries\python\versions\3.13.12\python.exe" set "PY=C:\Users\10498\.workbuddy\binaries\python\versions\3.13.12\python.exe"

rem 兜底：系统 python（需自行装好 PySide6）
if not defined PY set "PY=python"

echo 使用解释器：%PY%
echo 正在启动 DayZ 服务器控制台...
echo.
"%PY%" "%~dp0main_v2.py" %*
if errorlevel 1 (
    echo.
    echo [ERROR] 程序异常退出，详情见 data\crash_v2.log
    pause
)
