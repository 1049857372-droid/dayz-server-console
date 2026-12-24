@echo off
rem Old v1 launcher (main.py) is retired: forward to the v2 launcher bat.
rem Backup of the old file: *.bak_20261219_oldv1
cd /d "%~dp0"
for %%F in ("*_v2.bat") do call "%%~fF" %*
