@echo off
setlocal EnableExtensions
chcp 65001 >nul 2>nul
cd /d "%~dp0"
title DayZ Server Console v2 - Diagnostics

echo.
echo ============================================================
echo   DayZ Server Console v2 / diagnostics
echo ============================================================
echo.

echo [1] Launcher folder
echo     %~dp0
echo.
echo [2] Required files (v2)
for %%F in (main_v2.py app\window_v2.py app\theme_v2.py app\core.py data\defaults\serverDZ.cfg) do (
    if exist "%~dp0%%F" (echo     OK      %%F) else (echo     MISSING %%F)
)
for %%F in (data\console_v2.json data\presets_v2.json data\maps_v2.json) do (
    if exist "%~dp0%%F" (echo     OK      %%F) else (echo     (absent) %%F  - first run / reset state)
)
echo.

echo [3] Python candidates
set "FOUND=0"
for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do call :probe "%%~fD\python.exe"
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :probe "%%~fD\python.exe"
for /d %%D in ("C:\Python3*") do call :probe "%%~fD\python.exe"
for /d %%D in ("C:\Program Files\Python3*") do call :probe "%%~fD\python.exe"
for /f "delims=" %%P in ('where python 2^>nul') do call :probe "%%P"
if "%FOUND%"=="0" echo     none found
echo.

echo [4] PATH python (first hit)
where python 2>nul || echo     not on PATH
echo.

echo [5] Crash log
if exist "%~dp0data\crash_v2.log" (
    echo     data\crash_v2.log exists - last 20 lines:
    powershell -NoProfile -Command "Get-Content -Encoding UTF8 '%~dp0data\crash_v2.log' -Tail 20" 2>nul
) else (
    echo     no crash log recorded
)
echo.

echo ============================================================
echo   Starting v2 in console mode (errors will stay visible) ...
echo ============================================================
echo.
set "PYEXE="
if defined DAYZ_CONSOLE_PYTHON call :pick "%DAYZ_CONSOLE_PYTHON%"
if not defined PYEXE (
    for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if not defined PYEXE call :pick "%%~fD\python.exe"
)
if not defined PYEXE (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if not defined PYEXE call :pick "%%~fD\python.exe"
)
if not defined PYEXE (
    for /f "delims=" %%P in ('where python 2^>nul') do if not defined PYEXE call :pick "%%P"
)
if not defined PYEXE (
    echo [ERROR] no Python with PySide6 found, aborting.
    pause
    exit /b 1
)
echo Using: %PYEXE%
"%PYEXE%" "%~dp0main_v2.py" %*
echo.
echo [exit code] %errorlevel%
pause
exit /b 0

:probe
set "C=%~1"
if not exist "%C%" exit /b 0
set "SZ=0"
for %%F in ("%C%") do set "SZ=%%~zF"
set "MARK=no-PySide6"
if not "%SZ%"=="0" (
    "%C%" -c "import PySide6" >nul 2>nul && set "MARK=PySide6-OK"
)
if "%SZ%"=="0" set "MARK=store-stub-IGNORED"
echo     %MARK%  %C%  ^(%SZ% bytes^)
set "FOUND=1"
exit /b 0

:pick
set "C=%~1"
if not exist "%C%" exit /b 0
set "SZ=0"
for %%F in ("%C%") do set "SZ=%%~zF"
if "%SZ%"=="0" exit /b 0
"%C%" -c "import PySide6" >nul 2>nul
if errorlevel 1 exit /b 0
set "PYEXE=%C%"
exit /b 0
