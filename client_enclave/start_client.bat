@echo off
title CYBER PULSE Client Node Launcher
cd /d "%~dp0"

set "CLIENT_ID=win-prod-01"
set "OS_TYPE=windows"
set "SERVER_WS="
if not "%~1"=="" set "CLIENT_ID=%~1"
if not "%~2"=="" set "OS_TYPE=%~2"
if not "%~3"=="" set "SERVER_WS=%~3"

:: 0. Check for Client Updates from SOC Master (Silent fast check)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference = 'SilentlyContinue'; try { $cfg = if (Test-Path 'client_config.json') { Get-Content 'client_config.json' | ConvertFrom-Json } else { $null }; $sHost = if ($cfg -and $cfg.server_url) { $cfg.server_url } else { 'http://10.97.25.2:8000' }; $v = Invoke-RestMethod -Uri \"$sHost/api/client/version\" -TimeoutSec 3; if ($v -and (Test-Path 'version.json')) { $curr = Get-Content 'version.json' | ConvertFrom-Json; if ($curr.version -ne $v.version) { Write-Host \"[AutoUpdate] New Client version found ($($v.version)). Downloading...\"; Invoke-WebRequest -Uri $v.download_url -OutFile 'update.zip' -TimeoutSec 20; Expand-Archive -Path 'update.zip' -DestinationPath . -Force; Remove-Item 'update.zip' -Force; Set-Content -Path 'version.json' -Value (ConvertTo-Json $v); Write-Host \"[AutoUpdate] Client successfully updated to version $($v.version)\"; } } elseif ($v -and !(Test-Path 'version.json')) { Set-Content -Path 'version.json' -Value (ConvertTo-Json $v); } } catch { }"

:: Use virtual environment Python if available
set "PY_CMD=python"
set "PYW_CMD=pythonw"
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PY_CMD=%~dp0.venv\Scripts\python.exe"
    set "PYW_CMD=%~dp0.venv\Scripts\pythonw.exe"
)

echo ======================================================================
echo           CYBER PULSE ENDPOINT CLIENT ENCLAVE v2.3
echo ======================================================================
echo  Node Identifier:   %CLIENT_ID%
echo  OS Architecture:   %OS_TYPE%
echo  SOC Master Server: %SERVER_WS%
echo  Python Runtime:    %PY_CMD%
echo ======================================================================

:: 1. Cleanly restart Local Sniffer Daemon with current SOC Master endpoint (Port 9099)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":9099" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)
timeout /t 1 >nul 2>&1
echo [1/2] Starting Local Sniffer Daemon in STANDBY (Port 9099)...
if "%SERVER_WS%"=="" (
    start "" "%PYW_CMD%" client_sniffer.py --client_id %CLIENT_ID% --os_type %OS_TYPE%
) else (
    start "" "%PYW_CMD%" client_sniffer.py --client_id %CLIENT_ID% --os_type %OS_TYPE% --server_ws %SERVER_WS%
)

:: 2. Ensure Local Web UI Server is running on port 5174
netstat -ano | findstr ":5174" | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [2/2] Starting Standalone Client Dashboard UI (Port 5174)...
    start "" "%PYW_CMD%" client_server.py 5174
    ping 127.0.0.1 -n 3 >nul
)

echo Opening Standalone Client Dashboard Web App Window...
set "APP_URL=http://localhost:5174/client"

if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" (
    start "" "%LocalAppData%\Google\Chrome\Application\chrome.exe" --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
where msedge >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start msedge --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)
where chrome >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start chrome --disable-gpu --disable-software-rasterizer --app=%APP_URL% --window-size=1360,860
    exit /b 0
)

start %APP_URL%
exit /b 0
