@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if exist "runtime\ready.txt" exit /b 0
echo 正在准备本地识别环境，仅首次启动需联网。不会发送发票或台账。
if not exist "runtime\python.exe" (
  powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $zip=Join-Path $PWD 'python-embed.zip'; Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' -OutFile $zip; $hash=[Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($zip)); if([BitConverter]::ToString($hash).Replace('-','') -ne '4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3'){throw 'Python checksum failed'}; Add-Type -AssemblyName System.IO.Compression.FileSystem; [IO.Compression.ZipFile]::ExtractToDirectory($zip,(Join-Path $PWD 'runtime'))"
  if errorlevel 1 exit /b 1
)
>runtime\python312._pth (
  echo python312.zip
  echo .
  echo packages
  echo ..
  echo import site
)
"runtime\python.exe" -X utf8 -B prepare_runtime.py
exit /b %errorlevel%
