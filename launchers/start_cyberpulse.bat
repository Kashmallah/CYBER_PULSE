@echo off
title CYBER PULSE Multi-Host Cyber Defense Platform
cd /d "%~dp0.."

set "PATH=%~dp0..\node_portable\node-v20.11.1-win-x64;%PATH%"

echo ======================================================================
echo           CYBER PULSE MULTI-HOST CYBER DEFENSE PLATFORM v2.0
echo ======================================================================
echo.
echo [1/3] Initializing SQLite Security Database & Threat Catalog...
python backend\db_init.py

echo.
echo [2/3] Checking Central SOC Server Backend (Port 8000)...
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo       SOC Server Backend is already running on port 8000.
    goto :server_ready
)

echo       Starting SOC Master Server Backend (Port 8000)...
start "CYBER PULSE SOC Server" /min python backend\server_api.py

echo       Waiting for SOC Server to bind port 8000...
set /a attempts=0
:wait_server
ping 127.0.0.1 -n 2 >nul
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul 2>&1
if %ERRORLEVEL% EQU 0 goto :server_ready
set /a attempts+=1
if %attempts% LEQ 15 goto :wait_server
echo       [WARNING] Server taking longer than expected. Continuing...

:server_ready
echo       SOC Server Backend is ACTIVE on port 8000.

echo.
echo [3/3] Starting Local Telemetry Sniffer Daemon in STANDBY (Port 9099)...
echo       (Sniffer will ONLY activate when Client Dashboard is logged in)
set "SNIFFER_SCRIPT=sniffer\live_sniffer.py"
if not exist "%SNIFFER_SCRIPT%" set "SNIFFER_SCRIPT=live_sniffer.py"
start "CYBER PULSE Sniffer Daemon" /min python %SNIFFER_SCRIPT% --client_id win-prod-01 --os_type windows

echo.
echo ======================================================================
echo  OPERATIONAL DASHBOARD LINKS (Open in Separate Browsers / Windows):
echo  - SOC Master Server Dashboard:    http://localhost:8000/server
echo  - Endpoint Client Enclave HUD:    http://localhost:8000/client
echo  - Remote LAN Dashboard:           http://10.97.25.2:8000/server
echo ======================================================================
echo.

echo.
echo Launching CYBER PULSE Central SOC Master Desktop Dashboard...
set "ELECTRON_RUN_AS_NODE="

if exist "%~dp0..\desktop\node_modules\electron\dist\electron.exe" (
    start "" "%~dp0..\desktop\node_modules\electron\dist\electron.exe" "%~dp0..\desktop"
    goto :done
)

where msedge >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start msedge --app=http://localhost:8000/server --window-size=1440,900
    goto :done
)

where chrome >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    start chrome --app=http://localhost:8000/server --window-size=1440,900
    goto :done
)

start http://localhost:8000/server

:done
pause

