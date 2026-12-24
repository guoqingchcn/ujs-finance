@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0app" || exit /b 1
if not exist "runtime\ready.txt" call prepare.cmd
if not exist "runtime\ready.txt" (
  echo 环境准备失败，请使用完整离线包，或联网后重试。
  pause
  exit /b 1
)
"runtime\python.exe" -X utf8 -B app.py
pause
