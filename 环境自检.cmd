@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0app" || exit /b 1
if not exist "runtime\ready.txt" call prepare.cmd
if exist "runtime\python.exe" "runtime\python.exe" -X utf8 -B self_check.py
pause
