@echo off
setlocal
chcp 65001 >nul
echo ============================================================
echo   课题组报销工具 - 安全更新程序
echo   仅更新程序代码，绝不改动台账、发票、学校配置和 Excel 清单
echo   提示：更新前请先关闭正在运行的“启动填表.cmd”窗口
echo   离线更新：可直接将下载好的 .zip 拖到本文件图标上
echo ============================================================
echo.
cd /d "%~dp0app" || exit /b 1
if not exist "runtime\python.exe" (
  echo 未检测到本地运行时，请先运行“启动填表.cmd”或 app\prepare.cmd。
  pause
  exit /b 1
)
if "%~1"=="" (
  "runtime\python.exe" -X utf8 -B updater.py
) else (
  "runtime\python.exe" -X utf8 -B updater.py "%~1"
)
echo.
pause
